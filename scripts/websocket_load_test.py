#!/usr/bin/env python3
"""Concurrent WebSocket load and end-to-end delivery-latency probe.

Run against the real Docker/Nginx stack (from the repository root):

    backend\\.venv\\Scripts\\python.exe scripts\\websocket_load_test.py

The probe:
- verifies ``GET /api/health`` and reads the current persisted head;
- opens N WebSocket clients at that head with ``ready=1``;
- keeps them connected for a measurement window, then fetches the authoritative
  PostgreSQL-backed ball history for the same window;
- checks that every persisted delivery reached every connected client, that
  first-seen sequences are strictly ascending, and counts duplicate frames;
- computes persistence-to-client latency from each ball's persisted
  ``created_at`` timestamp to the client receive timestamp.

Latency is end-to-end: PostgreSQL insert -> outbox publisher -> Redis Pub/Sub ->
API hub -> WebSocket -> client. The client and backend clocks are expected to be
synchronised; the default target is the same local machine/Docker host.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

DEFAULT_HTTP_URL = "http://127.0.0.1:5173"
DEFAULT_MATCH_ID = "demo"
DEFAULT_CLIENTS = 50
DEFAULT_DURATION_SECONDS = 60.0
DEFAULT_GRACE_SECONDS = 2.5
DEFAULT_LATENCY_TARGET_SECONDS = 1.0
USER_AGENT = "krikbuzz-live-load-test/1.0"


def _http_json(url: str, timeout: float = 15.0) -> Any:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise RuntimeError(f"GET {url} returned HTTP {response.status}")
            return json.load(response)
    except urllib.error.URLError as exc:
        raise RuntimeError(f"GET {url} failed: {exc}") from exc


def _match_url(http_url: str, match_id: str, suffix: str = "") -> str:
    encoded = urllib.parse.quote(match_id, safe="")
    return f"{http_url.rstrip('/')}/api/matches/{encoded}{suffix}"


def _fetch_balls(http_url: str, match_id: str, since: int) -> list[dict[str, Any]]:
    payload = _http_json(_match_url(http_url, match_id, f"/balls?since={since}"))
    balls = payload.get("balls") if isinstance(payload, dict) else None
    if not isinstance(balls, list):
        raise RuntimeError("Ball history response did not contain a balls list")
    return [ball for ball in balls if isinstance(ball, dict)]


def _resolve_head(http_url: str, match_id: str) -> int:
    detail = _http_json(_match_url(http_url, match_id))
    head = detail.get("last_seq") if isinstance(detail, dict) else None
    if isinstance(head, int) and not isinstance(head, bool) and head >= 0:
        return head
    # Backward-compatible fallback for a backend without MatchDetail.last_seq.
    balls = _fetch_balls(http_url, match_id, 0)
    return max(
        (
            ball.get("seq")
            for ball in balls
            if isinstance(ball.get("seq"), int)
            and not isinstance(ball.get("seq"), bool)
            and ball["seq"] > 0
        ),
        default=0,
    )


def _parse_created_at(raw: Any) -> float:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("created_at is missing")
    text = raw.strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def _percentile(sorted_values: list[float], percentile: float) -> float | None:
    if not sorted_values:
        return None
    rank = max(1, math.ceil(percentile / 100.0 * len(sorted_values)))
    return sorted_values[min(rank, len(sorted_values)) - 1]


def _summarise(values: list[float]) -> dict[str, float | int | None]:
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "min": ordered[0] if ordered else None,
        "p50": _percentile(ordered, 50),
        "p95": _percentile(ordered, 95),
        "max": ordered[-1] if ordered else None,
        "mean": statistics.fmean(ordered) if ordered else None,
    }


def _build_ws_url(base: str, match_id: str, since: int) -> str:
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme not in {"ws", "wss"}:
        raise ValueError(f"WebSocket URL must use ws:// or wss://: {base}")
    query = dict(urllib.parse.parse_qsl(parsed.query))
    query.update({"matchId": match_id, "since": str(since), "ready": "1"})
    return urllib.parse.urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path or "/ws",
            urllib.parse.urlencode(query),
            "",
        )
    )


@dataclass
class ClientResult:
    index: int
    ws_url: str
    base_since: int
    connect_started_at: float = 0.0
    connected_at: float | None = None
    ready_at: float | None = None
    closed_at: float | None = None
    close_code: int | None = None
    close_reason: str | None = None
    disconnected_before_stop: bool = False
    error: str | None = None
    ball_frames: int = 0
    lifecycle_frames: int = 0
    stream_ready_frames: int = 0
    malformed_frames: int = 0
    cross_match_frames: int = 0
    duplicate_frames: int = 0
    out_of_order_frames: int = 0
    raw_gap_frames: int = 0
    advertised_head: int | None = None
    last_raw_seq: int = 0
    first_seen_at: dict[int, float] = field(default_factory=dict)
    ball_ids: dict[int, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.last_raw_seq = self.base_since


async def _run_client(
    result: ClientResult,
    match_id: str,
    stop_event: asyncio.Event,
    connect_timeout: float,
) -> None:
    result.connect_started_at = time.time()
    url = _build_ws_url(result.ws_url, match_id, result.base_since)
    try:
        async with connect(
            url,
            proxy=None,
            open_timeout=connect_timeout,
            close_timeout=3,
            ping_interval=20,
            ping_timeout=20,
            max_queue=512,
        ) as websocket:
            result.connected_at = time.time()
            while not stop_event.is_set():
                try:
                    raw = await asyncio.wait_for(websocket.recv(), timeout=0.5)
                except TimeoutError:
                    continue
                received_at = time.time()
                try:
                    payload = json.loads(raw)
                except (TypeError, ValueError):
                    result.malformed_frames += 1
                    continue
                if not isinstance(payload, dict):
                    result.malformed_frames += 1
                    continue
                if payload.get("match_id") != match_id:
                    result.cross_match_frames += 1
                    continue
                event_type = payload.get("type")
                if event_type == "stream_ready":
                    result.stream_ready_frames += 1
                    if result.ready_at is None:
                        result.ready_at = received_at
                    advertised = payload.get("last_seq")
                    if isinstance(advertised, int) and not isinstance(advertised, bool):
                        result.advertised_head = max(
                            result.advertised_head or 0, advertised
                        )
                    continue
                if event_type == "ball":
                    seq = payload.get("seq")
                    if not isinstance(seq, int) or isinstance(seq, bool) or seq <= 0:
                        result.malformed_frames += 1
                        continue
                    result.ball_frames += 1
                    if seq in result.first_seen_at:
                        result.duplicate_frames += 1
                        continue
                    result.first_seen_at[seq] = received_at
                    ball_id = payload.get("ball_id")
                    if isinstance(ball_id, str):
                        result.ball_ids[seq] = ball_id
                    if seq <= result.last_raw_seq:
                        result.out_of_order_frames += 1
                    elif seq > result.last_raw_seq + 1:
                        result.raw_gap_frames += 1
                    result.last_raw_seq = max(result.last_raw_seq, seq)
                    continue
                if isinstance(event_type, str):
                    result.lifecycle_frames += 1
                else:
                    result.malformed_frames += 1
    except ConnectionClosed as exc:
        received = exc.rcvd
        result.close_code = received.code if received is not None else None
        result.close_reason = received.reason if received is not None else None
        if not stop_event.is_set():
            result.disconnected_before_stop = True
            result.error = (
                f"connection closed before stop (code={result.close_code}, "
                f"reason={result.close_reason!r})"
            )
    except Exception as exc:
        if not stop_event.is_set():
            result.disconnected_before_stop = True
            result.error = f"{type(exc).__name__}: {exc}"
    finally:
        result.closed_at = time.time()


async def _wait_for_ready(
    clients: list[ClientResult],
    ready_timeout: float,
) -> tuple[float | None, list[ClientResult]]:
    deadline = time.monotonic() + ready_timeout
    while time.monotonic() < deadline:
        failed = [
            client
            for client in clients
            if client.error is not None or client.disconnected_before_stop
        ]
        ready = [client for client in clients if client.ready_at is not None]
        if len(ready) + len(failed) >= len(clients):
            if len(ready) == len(clients):
                return max(client.ready_at or 0.0 for client in ready), []
            return None, failed or clients
        await asyncio.sleep(0.05)
    not_ready = [client for client in clients if client.ready_at is None]
    return None, not_ready


def _missing_by_client(
    clients: list[ClientResult],
    expected: set[int],
) -> dict[int, list[int]]:
    missing: dict[int, list[int]] = {}
    for client in clients:
        absent = sorted(expected.difference(client.first_seen_at))
        if absent:
            missing[client.index] = absent
    return missing


def _latency_samples(
    clients: list[ClientResult],
    created_at: dict[int, float],
    expected: set[int],
    not_before: float | None = None,
) -> list[float]:
    samples: list[float] = []
    for client in clients:
        for seq in expected:
            received_at = client.first_seen_at.get(seq)
            persisted_at = created_at.get(seq)
            if received_at is None or persisted_at is None:
                continue
            if not_before is not None and persisted_at < not_before:
                continue
            samples.append(received_at - persisted_at)
    return samples


def _format_seconds(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}s"


def _group_summary(
    clients: list[ClientResult],
    missing: dict[int, list[int]],
    created_at: dict[int, float],
    expected: set[int],
    live_not_before: float | None,
) -> list[dict[str, Any]]:
    groups: dict[str, list[ClientResult]] = {}
    for client in clients:
        groups.setdefault(client.ws_url, []).append(client)
    summaries: list[dict[str, Any]] = []
    for url, members in sorted(groups.items()):
        group_missing = sum(
            len(seqs)
            for index, seqs in missing.items()
            if index in {client.index for client in members}
        )
        live_samples = _latency_samples(members, created_at, expected, live_not_before)
        summaries.append(
            {
                "ws_url": url,
                "clients": len(members),
                "ready": sum(client.ready_at is not None for client in members),
                "missing_deliveries": group_missing,
                "live_latency": _summarise(live_samples),
            }
        )
    return summaries


def _print_report(report: dict[str, Any]) -> None:
    print("Krikbuzz Live — WebSocket load and delivery-latency probe")
    print(f"HTTP target: {report['http_url']}")
    print(f"Match: {report['match_id']}  base since: {report['base_since']}")
    print(
        f"Clients requested: {report['clients_requested']}  "
        f"connected: {report['connected_clients']}  "
        f"ready: {report['ready_clients']}"
    )
    print(
        f"Measurement window: {report['duration_seconds']:.1f}s  "
        f"grace: {report['grace_seconds']:.1f}s"
    )
    print(
        f"Persisted deliveries in ground truth: {report['ground_truth_balls']} "
        f"(seq {report['ground_truth_min_seq']}..{report['ground_truth_max_seq']})"
    )
    print(
        f"Ball frames: {report['ball_frames']}  "
        f"lifecycle frames: {report['lifecycle_frames']}  "
        f"stream_ready frames: {report['stream_ready_frames']}"
    )
    print(
        f"Duplicate ball frames: {report['duplicate_frames']}  "
        f"out-of-order unique frames: {report['out_of_order_frames']}  "
        f"raw gap frames: {report['raw_gap_frames']}"
    )
    print(
        f"Missing deliveries (client x ball): {report['missing_deliveries']}  "
        f"disconnects before stop: {report['disconnects_before_stop']}"
    )
    if report["malformed_frames"] or report["cross_match_frames"]:
        print(
            f"Malformed frames: {report['malformed_frames']}  "
            f"cross-match frames: {report['cross_match_frames']}"
        )
    live = report["live_latency"]
    print("Persistence-to-client latency (live balls after all clients ready):")
    print(
        f"  samples={live['count']}  p50={_format_seconds(live['p50'])}  "
        f"p95={_format_seconds(live['p95'])}  max={_format_seconds(live['max'])}"
    )
    all_latency = report["all_expected_latency"]
    print(
        "All expected deliveries (includes startup replay): "
        f"samples={all_latency['count']}  "
        f"p50={_format_seconds(all_latency['p50'])}  "
        f"p95={_format_seconds(all_latency['p95'])}  "
        f"max={_format_seconds(all_latency['max'])}"
    )
    print(
        f"Latency target: <= {report['latency_target_seconds']:.3f}s for every "
        f"live sample: {'PASS' if report['latency_target_pass'] else 'FAIL'}"
    )
    if report["negative_latency_samples"]:
        print(
            "WARNING: negative latency samples observed "
            f"({report['negative_latency_samples']}); check clock synchronisation."
        )
    print("Per WebSocket endpoint:")
    for group in report["endpoint_groups"]:
        live_group = group["live_latency"]
        print(
            f"  {group['ws_url']}  clients={group['clients']}  "
            f"ready={group['ready']}  missing={group['missing_deliveries']}  "
            f"p95={_format_seconds(live_group['p95'])}  "
            f"max={_format_seconds(live_group['max'])}"
        )
    if report["failure_reasons"]:
        print("FAILURE REASONS:")
        for reason in report["failure_reasons"]:
            print(f"  - {reason}")
    else:
        print("RESULT: PASS")


async def run(args: argparse.Namespace) -> dict[str, Any]:
    http_url = args.http_url.rstrip("/")
    health = _http_json(f"{http_url}/api/health")
    if health != {"status": "ok"}:
        raise RuntimeError(f"Unexpected health response: {health!r}")
    base_since = await asyncio.to_thread(_resolve_head, http_url, args.match_id)
    base_since = max(0, base_since - args.rewind)
    ws_urls = args.ws_url or [
        urllib.parse.urlunsplit(
            (
                "wss" if http_url.startswith("https://") else "ws",
                urllib.parse.urlsplit(http_url).netloc,
                "/ws",
                "",
                "",
            )
        )
    ]
    for ws_url in ws_urls:
        _build_ws_url(ws_url, args.match_id, base_since)

    clients = [
        ClientResult(
            index=index,
            ws_url=ws_urls[index % len(ws_urls)],
            base_since=base_since,
        )
        for index in range(args.clients)
    ]
    stop_event = asyncio.Event()
    tasks = [
        asyncio.create_task(
            _run_client(
                client,
                args.match_id,
                stop_event,
                args.connect_timeout,
            ),
            name=f"load-client-{client.index}",
        )
        for client in clients
    ]

    failure_reasons: list[str] = []
    ready_all_at: float | None = None
    try:
        ready_all_at, not_ready = await _wait_for_ready(clients, args.ready_timeout)
        if ready_all_at is None:
            failure_reasons.append(
                "not all clients reached stream_ready: "
                + ", ".join(
                    f"#{client.index}:{client.error or 'no stream_ready'}"
                    for client in not_ready[:5]
                )
            )
        # Keep measuring even if a client failed to connect; the report will
        # show the exact shortfall instead of hiding it.
        measurement_start = time.time()
        await asyncio.sleep(args.duration)
        cutoff = time.time()
        ground_truth = await asyncio.to_thread(
            _fetch_balls, http_url, args.match_id, base_since
        )
        fetched_at = time.time()

        ground_truth = [
            ball
            for ball in ground_truth
            if ball.get("match_id") == args.match_id
            and isinstance(ball.get("seq"), int)
            and not isinstance(ball.get("seq"), bool)
            and ball["seq"] > base_since
        ]
        ground_truth.sort(key=lambda ball: ball["seq"])
        created_at: dict[int, float] = {}
        expected_ball_ids: dict[int, str] = {}
        for ball in ground_truth:
            try:
                created_at[ball["seq"]] = _parse_created_at(ball.get("created_at"))
            except (KeyError, TypeError, ValueError) as exc:
                failure_reasons.append(
                    f"ball seq {ball.get('seq')} has an invalid created_at: {exc}"
                )
            if isinstance(ball.get("id"), str):
                expected_ball_ids[ball["seq"]] = ball["id"]
        id_mismatches = sum(
            1
            for client in clients
            for seq, expected_id in expected_ball_ids.items()
            if seq in client.first_seen_at
            and client.ball_ids.get(seq) != expected_id
        )
        expected = set(created_at)
        gt_head = max(expected, default=base_since)

        await asyncio.sleep(args.grace)
        stop_event.set()
        await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        stop_event.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    missing = _missing_by_client(clients, expected)
    missing_total = sum(len(seqs) for seqs in missing.values())
    live_not_before = ready_all_at
    all_latency = _latency_samples(clients, created_at, expected)
    live_latency = _latency_samples(clients, created_at, expected, live_not_before)
    negative_latency = sum(1 for sample in all_latency if sample < 0)
    live_summary = _summarise(live_latency)
    all_summary = _summarise(all_latency)

    disconnects = sum(client.disconnected_before_stop for client in clients)
    connected = sum(client.connected_at is not None for client in clients)
    ready = sum(client.ready_at is not None for client in clients)
    ball_frames = sum(client.ball_frames for client in clients)
    lifecycle_frames = sum(client.lifecycle_frames for client in clients)
    stream_ready_frames = sum(client.stream_ready_frames for client in clients)
    duplicate_frames = sum(client.duplicate_frames for client in clients)
    out_of_order = sum(client.out_of_order_frames for client in clients)
    raw_gaps = sum(client.raw_gap_frames for client in clients)
    malformed = sum(client.malformed_frames for client in clients)
    cross_match = sum(client.cross_match_frames for client in clients)

    if not ground_truth:
        failure_reasons.append(
            "ground truth contained no persisted deliveries in the measurement window"
        )
    if ready < args.clients:
        failure_reasons.append(
            f"only {ready}/{args.clients} clients reached stream_ready"
        )
    if disconnects:
        failure_reasons.append(
            f"{disconnects} client(s) disconnected before the probe stopped"
        )
    if missing_total:
        failure_reasons.append(
            f"{missing_total} expected delivery copy/copies were missing"
        )
    if out_of_order:
        failure_reasons.append(
            f"{out_of_order} unique ball frame(s) arrived out of order"
        )
    if id_mismatches:
        failure_reasons.append(
            f"{id_mismatches} received frame(s) carried a ball_id that does not "
            "match the persisted row for that seq"
        )
    if malformed:
        failure_reasons.append(f"{malformed} malformed frame(s) received")
    if cross_match:
        failure_reasons.append(f"{cross_match} cross-match frame(s) received")
    if not live_latency:
        failure_reasons.append(
            "no live latency samples were measured after all clients were ready"
        )
    latency_target_pass = bool(live_latency) and all(
        sample <= args.latency_target for sample in live_latency
    )
    if not latency_target_pass and live_latency:
        failure_reasons.append(
            f"live latency exceeded {args.latency_target:.3f}s for at least one sample"
        )
    if negative_latency:
        failure_reasons.append(
            f"{negative_latency} negative latency sample(s) indicate clock skew"
        )

    report: dict[str, Any] = {
        "http_url": http_url,
        "ws_urls": ws_urls,
        "match_id": args.match_id,
        "clients_requested": args.clients,
        "connected_clients": connected,
        "ready_clients": ready,
        "base_since": base_since,
        "duration_seconds": args.duration,
        "grace_seconds": args.grace,
        "measurement_started_at": measurement_start,
        "cutoff_at": cutoff,
        "ground_truth_fetched_at": fetched_at,
        "ground_truth_balls": len(ground_truth),
        "ground_truth_min_seq": min(expected) if expected else None,
        "ground_truth_max_seq": gt_head,
        "expected_delivery_copies": len(expected) * len(clients),
        "ball_frames": ball_frames,
        "lifecycle_frames": lifecycle_frames,
        "stream_ready_frames": stream_ready_frames,
        "duplicate_frames": duplicate_frames,
        "out_of_order_frames": out_of_order,
        "raw_gap_frames": raw_gaps,
        "payload_id_mismatches": id_mismatches,
        "malformed_frames": malformed,
        "cross_match_frames": cross_match,
        "missing_deliveries": missing_total,
        "missing_by_client": {str(k): v[:20] for k, v in missing.items()},
        "disconnects_before_stop": disconnects,
        "all_expected_latency": all_summary,
        "live_latency": live_summary,
        "negative_latency_samples": negative_latency,
        "latency_target_seconds": args.latency_target,
        "latency_target_pass": latency_target_pass,
        "endpoint_groups": _group_summary(
            clients,
            missing,
            created_at,
            expected,
            live_not_before,
        ),
        "failure_reasons": failure_reasons,
        "client_errors": [
            {
                "index": client.index,
                "ws_url": client.ws_url,
                "error": client.error,
                "close_code": client.close_code,
                "close_reason": client.close_reason,
            }
            for client in clients
            if client.error is not None
        ],
        "generated_at": datetime.now(UTC).isoformat(),
    }
    return report


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Concurrent WebSocket load and delivery-latency probe",
    )
    parser.add_argument("--http-url", default=DEFAULT_HTTP_URL)
    parser.add_argument("--match-id", default=DEFAULT_MATCH_ID)
    parser.add_argument(
        "--ws-url",
        action="append",
        default=None,
        help=(
            "WebSocket endpoint; repeat to spread clients across backend "
            "instances. Defaults to <http-url>/ws."
        ),
    )
    parser.add_argument("--clients", type=int, default=DEFAULT_CLIENTS)
    parser.add_argument(
        "--rewind",
        type=int,
        default=0,
        help=(
            "Start clients this many persisted deliveries behind the head so "
            "the WebSocket replay path is exercised under load (default 0)."
        ),
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=DEFAULT_DURATION_SECONDS,
        help="Measurement seconds after all clients are ready (default 60).",
    )
    parser.add_argument(
        "--grace",
        type=float,
        default=DEFAULT_GRACE_SECONDS,
        help="Extra collection seconds after the ground-truth snapshot.",
    )
    parser.add_argument("--connect-timeout", type=float, default=20.0)
    parser.add_argument("--ready-timeout", type=float, default=20.0)
    parser.add_argument(
        "--latency-target",
        type=float,
        default=DEFAULT_LATENCY_TARGET_SECONDS,
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path to write the full JSON report.",
    )
    args = parser.parse_args(argv)
    if args.clients < 1:
        parser.error("--clients must be at least 1")
    if args.duration <= 0:
        parser.error("--duration must be positive")
    if args.grace < 0:
        parser.error("--grace cannot be negative")
    if args.rewind < 0:
        parser.error("--rewind cannot be negative")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    try:
        report = asyncio.run(run(args))
    except KeyboardInterrupt:
        print("Interrupted before the probe completed.", file=sys.stderr)
        return 130
    _print_report(report)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
        print(f"JSON report: {args.json_out}")
    return 0 if not report["failure_reasons"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

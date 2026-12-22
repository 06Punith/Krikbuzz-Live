"""Integration tests for over predictions, exactly-once scoring and leaderboard."""

from __future__ import annotations

import asyncio
from typing import Any

from httpx import AsyncClient
from sqlalchemy import delete, func, select

from app.db.session import get_session_factory
from app.models.engagement import Prediction, PredictionScore
from app.models.match import MatchCycle
from app.models.scoring import Innings, OutboxEvent
from app.schemas.engagement import PredictionRequest
from app.services.cricket_engine import DeliverySpec
from app.services.prediction_service import (
    PredictionConflictError,
    bucket_for_runs,
    reconcile_unsettled_predictions,
    score_for_bucket,
    settle_over,
    submit_prediction,
)
from app.services.scoring_service import record_delivery
from app.simulator.demo_data import DEMO_MATCH_ID
from tests.cricket_helpers import deliver, deliver_sequence, initialize_demo
from tests.engagement_helpers import make_fan


async def _predict(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    innings: int,
    over: int,
    bucket: str,
    extra: dict[str, Any] | None = None,
) -> Any:
    payload: dict[str, Any] = {
        "innings": innings,
        "over": over,
        "bucket": bucket,
    }
    if extra:
        payload.update(extra)
    return await client.post(
        f"/api/matches/{DEMO_MATCH_ID}/predictions",
        json=payload,
        headers=headers,
    )


async def _prediction_count() -> int:
    async with get_session_factory()() as session:
        return int(
            await session.scalar(select(func.count()).select_from(Prediction)) or 0
        )


async def _score_rows() -> list[PredictionScore]:
    async with get_session_factory()() as session:
        rows = list(
            await session.scalars(
                select(PredictionScore).order_by(PredictionScore.scored_at)
            )
        )
        session.expunge_all()
        return rows


async def _outbox_rows() -> list[OutboxEvent]:
    async with get_session_factory()() as session:
        rows = list(
            await session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.match_id == DEMO_MATCH_ID)
                .order_by(OutboxEvent.id)
            )
        )
        session.expunge_all()
        return rows


def test_bucket_boundaries_and_scoring_matrix() -> None:
    assert bucket_for_runs(0) == "0-5"
    assert bucket_for_runs(5) == "0-5"
    assert bucket_for_runs(6) == "6-10"
    assert bucket_for_runs(10) == "6-10"
    assert bucket_for_runs(11) == "11+"
    assert bucket_for_runs(25) == "11+"

    assert score_for_bucket("0-5", "0-5") == (10, True, True)
    assert score_for_bucket("6-10", "0-5") == (3, False, True)
    assert score_for_bucket("11+", "0-5") == (0, False, False)
    assert score_for_bucket("6-10", "6-10") == (10, True, True)
    assert score_for_bucket("0-5", "6-10") == (3, False, True)
    assert score_for_bucket("11+", "6-10") == (3, False, True)
    assert score_for_bucket("11+", "11+") == (10, True, True)
    assert score_for_bucket("6-10", "11+") == (3, False, True)
    assert score_for_bucket("0-5", "11+") == (0, False, False)


async def test_prediction_auth_validation_and_initial_state(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    _, headers = await make_fan(name="Predictor")

    unauth_post = await client.post(
        f"/api/matches/{DEMO_MATCH_ID}/predictions",
        json={"innings": 1, "over": 1, "bucket": "0-5"},
    )
    assert unauth_post.status_code == 401
    unauth_get = await client.get(f"/api/matches/{DEMO_MATCH_ID}/predictions")
    assert unauth_get.status_code == 401

    # Fresh database state: unknown match and invalid payloads are rejected.
    other = await client.post(
        "/api/matches/unknown-match/predictions",
        json={"innings": 1, "over": 1, "bucket": "0-5"},
        headers=headers,
    )
    assert other.status_code == 404
    other_state = await client.get(
        "/api/matches/unknown-match/predictions", headers=headers
    )
    assert other_state.status_code == 404

    for bad in (
        {"innings": 0, "over": 1, "bucket": "0-5"},
        {"innings": 3, "over": 1, "bucket": "0-5"},
        {"innings": 1, "over": 0, "bucket": "0-5"},
        {"innings": 1, "over": 21, "bucket": "0-5"},
        {"innings": 1, "over": 1, "bucket": "12"},
        {"innings": 1, "over": 1},
    ):
        response = await client.post(
            f"/api/matches/{DEMO_MATCH_ID}/predictions",
            json=bad,
            headers=headers,
        )
        assert response.status_code == 422, bad

    # None of the rejected attempts persisted a prediction.
    assert await _prediction_count() == 0


async def test_prediction_flow_duplicate_lock_and_revealed_state(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan_a, headers_a = await make_fan(name="Fan A")
    _, headers_b = await make_fan(name="Fan B")

    initial = await client.get(
        f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers_a
    )
    assert initial.status_code == 200
    state = initial.json()
    assert state["match_id"] == DEMO_MATCH_ID
    assert state["cycle_number"] == 1
    assert state["innings_number"] == 1
    assert state["open_over"] == 1
    assert state["open_over_state"] == "open"
    assert state["my_prediction"] is None
    assert state["last_settled"] is None
    assert state["history"] == []
    assert state["total_points"] == 0

    # Extra client fields are ignored; identity never comes from the body.
    submitted = await _predict(
        client,
        headers_a,
        innings=1,
        over=1,
        bucket="0-5",
        extra={"user_id": "00000000-0000-0000-0000-000000000000", "points": 999},
    )
    assert submitted.status_code == 200, submitted.text
    prediction = submitted.json()
    assert prediction["match_id"] == DEMO_MATCH_ID
    assert prediction["cycle_number"] == 1
    assert prediction["innings_number"] == 1
    assert prediction["over_number"] == 1
    assert prediction["bucket"] == "0-5"
    assert prediction["status"] == "pending"
    assert prediction["points"] is None
    assert prediction["created_at"]
    assert await _prediction_count() == 1

    async with get_session_factory()() as session:
        row = await session.scalar(select(Prediction))
        assert row is not None
        assert row.user_id == fan_a.id
        assert row.settled_at is None

    duplicate = await _predict(client, headers_a, innings=1, over=1, bucket="6-10")
    assert duplicate.status_code == 409

    state_a = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers_a)
    ).json()
    assert state_a["open_over"] == 1
    assert state_a["open_over_state"] == "submitted"
    assert state_a["my_prediction"]["id"] == prediction["id"]
    assert len(state_a["history"]) == 1

    state_b = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers_b)
    ).json()
    assert state_b["open_over_state"] == "open"
    assert state_b["my_prediction"] is None

    future = await _predict(client, headers_a, innings=1, over=2, bucket="6-10")
    assert future.status_code == 409
    future_b = await _predict(client, headers_b, innings=1, over=2, bucket="6-10")
    assert future_b.status_code == 409

    # The first delivery starts over 1 and opens over 2 for prediction.
    first_ball = await deliver(DeliverySpec())
    assert first_ball.over_number == 1
    started = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers_a)
    ).json()
    assert started["open_over"] == 2
    assert started["open_over_state"] == "open"

    too_late = await _predict(client, headers_a, innings=1, over=1, bucket="11+")
    assert too_late.status_code == 409
    too_late_b = await _predict(client, headers_b, innings=1, over=1, bucket="11+")
    assert too_late_b.status_code == 409

    next_over = await _predict(client, headers_a, innings=1, over=2, bucket="0-5")
    assert next_over.status_code == 200
    assert next_over.json()["over_number"] == 2

    still_future = await _predict(client, headers_a, innings=1, over=3, bucket="0-5")
    assert still_future.status_code == 409

    # Complete over 1 with dots: actual bucket 0-5 reveals 10 points for A.
    await deliver_sequence([DeliverySpec() for _ in range(5)])

    revealed = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers_a)
    ).json()
    assert revealed["open_over"] == 2
    assert revealed["open_over_state"] == "submitted"
    assert revealed["total_points"] == 10
    assert revealed["my_prediction"]["over_number"] == 2
    assert revealed["my_prediction"]["status"] == "pending"
    history = revealed["history"]
    assert [item["over_number"] for item in history] == [2, 1]
    scored_item = history[1]
    assert scored_item["status"] == "scored"
    assert scored_item["points"] == 10
    assert scored_item["is_exact"] is True
    assert scored_item["is_correct"] is True
    assert scored_item["actual_runs"] == 0
    assert scored_item["actual_bucket"] == "0-5"
    assert scored_item["scored_at"] is not None
    assert revealed["last_settled"]["id"] == prediction["id"]

    board = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/leaderboard", headers=headers_a)
    ).json()
    assert board["total"] == 1
    assert board["entries"][0]["user_id"] == str(fan_a.id)
    assert board["entries"][0]["total_points"] == 10
    assert board["entries"][0]["predictions_made"] == 1
    assert board["entries"][0]["exact_predictions"] == 1
    assert board["entries"][0]["correct_predictions"] == 1
    assert board["entries"][0]["accuracy"] == 100.0
    assert board["current_user"]["user_id"] == str(fan_a.id)


async def test_scoring_three_buckets_extras_and_leaderboard_ranking(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan_a, headers_a = await make_fan(name="Aarav")
    fan_b, headers_b = await make_fan(name="Bina")
    fan_c, headers_c = await make_fan(name="Chetan")
    fan_d, headers_d = await make_fan(name="Divya")

    # Over 1 actual 0 runs -> bucket 0-5.
    for headers, bucket in (
        (headers_a, "0-5"),
        (headers_b, "6-10"),
        (headers_c, "11+"),
    ):
        assert (
            await _predict(client, headers, innings=1, over=1, bucket=bucket)
        ).status_code == 200
    await deliver_sequence([DeliverySpec() for _ in range(6)])

    # Over 2 actual 6 runs (all from six wides plus dots) -> bucket 6-10.
    for headers, bucket in (
        (headers_a, "6-10"),
        (headers_b, "11+"),
        (headers_c, "0-5"),
    ):
        assert (
            await _predict(client, headers, innings=1, over=2, bucket=bucket)
        ).status_code == 200
    over_two_specs = (
        [DeliverySpec() for _ in range(5)]
        + [DeliverySpec(extra_type="wide", extra_runs=1) for _ in range(6)]
        + [DeliverySpec()]
    )
    over_two = await deliver_sequence(over_two_specs)
    assert over_two[-1].over_number == 2
    assert over_two[-1].total_runs == 6

    # Over 3 actual 12 runs -> bucket 11+.
    for headers, bucket in (
        (headers_a, "11+"),
        (headers_b, "0-5"),
        (headers_c, "6-10"),
    ):
        assert (
            await _predict(client, headers, innings=1, over=3, bucket=bucket)
        ).status_code == 200
    over_three_specs = [
        DeliverySpec(batter_runs=6),
        DeliverySpec(batter_runs=6),
        *[DeliverySpec() for _ in range(4)],
    ]
    over_three = await deliver_sequence(over_three_specs)
    assert over_three[-1].over_number == 3
    assert over_three[-1].total_runs == 18

    # D has only a pending prediction for the open over 4; not on the board.
    pending_d = await _predict(client, headers_d, innings=1, over=4, bucket="0-5")
    assert pending_d.status_code == 200
    assert pending_d.json()["status"] == "pending"

    anonymous = await client.get(f"/api/matches/{DEMO_MATCH_ID}/leaderboard")
    assert anonymous.status_code == 200
    board = anonymous.json()
    assert board["match_id"] == DEMO_MATCH_ID
    assert board["total"] == 3
    assert board["limit"] is None
    assert board["offset"] == 0
    assert board["current_user"] is None
    entries = board["entries"]
    assert [entry["name"] for entry in entries] == ["Aarav", "Bina", "Chetan"]
    assert [entry["rank"] for entry in entries] == [1, 2, 2]
    assert [entry["total_points"] for entry in entries] == [30, 6, 6]
    assert [entry["predictions_made"] for entry in entries] == [3, 3, 3]
    assert [entry["exact_predictions"] for entry in entries] == [3, 0, 0]
    assert [entry["correct_predictions"] for entry in entries] == [3, 2, 2]
    assert [entry["accuracy"] for entry in entries] == [100.0, 66.67, 66.67]
    assert entries[0]["user_id"] == str(fan_a.id)
    assert entries[1]["user_id"] == str(fan_b.id)
    assert entries[2]["user_id"] == str(fan_c.id)
    assert set(entries[0]) == {
        "rank",
        "user_id",
        "name",
        "total_points",
        "predictions_made",
        "exact_predictions",
        "correct_predictions",
        "accuracy",
    }
    assert "@" not in anonymous.text  # No private email leaks.

    # Current user is returned even when outside the requested page.
    paged_c = await client.get(
        f"/api/matches/{DEMO_MATCH_ID}/leaderboard?limit=2&offset=0",
        headers=headers_c,
    )
    assert paged_c.status_code == 200
    paged = paged_c.json()
    assert paged["total"] == 3
    assert paged["limit"] == 2
    assert paged["offset"] == 0
    assert [entry["name"] for entry in paged["entries"]] == ["Aarav", "Bina"]
    assert paged["current_user"]["name"] == "Chetan"
    assert paged["current_user"]["rank"] == 2

    second_page = await client.get(
        f"/api/matches/{DEMO_MATCH_ID}/leaderboard?limit=2&offset=2"
    )
    assert [entry["name"] for entry in second_page.json()["entries"]] == ["Chetan"]

    current_d = await client.get(
        f"/api/matches/{DEMO_MATCH_ID}/leaderboard", headers=headers_d
    )
    assert current_d.json()["current_user"] is None
    assert [entry["name"] for entry in current_d.json()["entries"]] == [
        "Aarav",
        "Bina",
        "Chetan",
    ]

    assert (
        await client.get(
            f"/api/matches/{DEMO_MATCH_ID}/leaderboard",
            headers={"Authorization": "Bearer not-a-token"},
        )
    ).status_code == 401
    assert (
        await client.get("/api/matches/unknown-match/leaderboard")
    ).status_code == 404
    for query in ("limit=0", "limit=201", "offset=-1"):
        assert (
            await client.get(f"/api/matches/{DEMO_MATCH_ID}/leaderboard?{query}")
        ).status_code == 422

    # Persisted only: 9 scored predictions, D still pending and unsettled.
    scores = await _score_rows()
    assert len(scores) == 9
    assert all(score.actual_bucket in {"0-5", "6-10", "11+"} for score in scores)
    async with get_session_factory()() as session:
        d_prediction = await session.scalar(
            select(Prediction).where(Prediction.user_id == fan_d.id)
        )
        assert d_prediction is not None
        assert d_prediction.settled_at is None

    # Three leaderboard outbox events, each inserted right after its over's
    # final ball event in the same transaction.
    events = await _outbox_rows()
    leaderboard_events = [
        event for event in events if event.event_type == "leaderboard"
    ]
    assert len(leaderboard_events) == 3
    assert all(
        event.payload == {"type": "leaderboard", "match_id": DEMO_MATCH_ID}
        for event in leaderboard_events
    )
    for index, event in enumerate(events):
        if event.event_type == "leaderboard":
            assert index > 0
            assert events[index - 1].event_type == "ball"
    for event in leaderboard_events:
        assert event.cycle_id is not None

    state_a = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers_a)
    ).json()
    assert state_a["total_points"] == 30
    assert state_a["open_over"] == 4
    assert state_a["open_over_state"] == "open"
    assert len(state_a["history"]) == 3
    assert all(item["status"] == "scored" for item in state_a["history"])
    assert state_a["last_settled"]["over_number"] == 3


async def test_settlement_is_idempotent_and_reconcile_recovers_missed_scores(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan, headers = await make_fan(name="Crash Fan")
    submitted = await _predict(client, headers, innings=1, over=1, bucket="0-5")
    assert submitted.status_code == 200
    prediction_id = submitted.json()["id"]

    await deliver_sequence([DeliverySpec() for _ in range(6)])
    assert len(await _score_rows()) == 1
    assert (
        len(
            [
                event
                for event in await _outbox_rows()
                if event.event_type == "leaderboard"
            ]
        )
        == 1
    )

    # Direct repeat settlement is a no-op.
    async with get_session_factory()() as session:
        async with session.begin():
            cycle_id, innings_id = await _ids_for_first_innings(session)
            repeat = await settle_over(
                session,
                match_id=DEMO_MATCH_ID,
                cycle_id=cycle_id,
                innings_id=innings_id,
                innings_number=1,
                over_number=1,
                actual_runs=0,
            )
    assert repeat.scored_predictions == 0
    assert len(await _score_rows()) == 1

    # Simulate a crash that lost the score and leaderboard event but kept the
    # ball data and prediction row.
    async with get_session_factory()() as session:
        async with session.begin():
            await session.execute(delete(PredictionScore))
            await session.execute(
                delete(OutboxEvent).where(OutboxEvent.event_type == "leaderboard")
            )
            prediction = await session.get(Prediction, prediction_id)
            assert prediction is not None
            prediction.settled_at = None
    assert len(await _score_rows()) == 0

    async def reconcile_once() -> int:
        async with get_session_factory()() as session:
            async with session.begin():
                return await reconcile_unsettled_predictions(session, DEMO_MATCH_ID)

    results = await asyncio.gather(reconcile_once(), reconcile_once())
    assert sum(results) == 1
    assert sorted(results) == [0, 1]
    assert len(await _score_rows()) == 1
    board = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/leaderboard", headers=headers)
    ).json()
    assert board["entries"][0]["total_points"] == 10
    assert (
        len(
            [
                event
                for event in await _outbox_rows()
                if event.event_type == "leaderboard"
            ]
        )
        == 1
    )

    # Reading the state repeatedly never duplicates score rows or events.
    for _ in range(2):
        state = (
            await client.get(
                f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers
            )
        ).json()
        assert state["total_points"] == 10
        assert state["last_settled"]["id"] == prediction_id
    assert len(await _score_rows()) == 1
    assert (
        len(
            [
                event
                for event in await _outbox_rows()
                if event.event_type == "leaderboard"
            ]
        )
        == 1
    )
    async with get_session_factory()() as session:
        assert await reconcile_unsettled_predictions(session, DEMO_MATCH_ID) == 0
    assert await _prediction_count() == 1


async def _ids_for_first_innings(session: Any) -> tuple[Any, Any]:
    cycle = await session.scalar(
        select(MatchCycle).where(
            MatchCycle.match_id == DEMO_MATCH_ID, MatchCycle.cycle_number == 1
        )
    )
    assert cycle is not None
    innings = await session.scalar(
        select(Innings).where(Innings.cycle_id == cycle.id, Innings.innings_number == 1)
    )
    assert innings is not None
    return cycle.id, innings.id


async def test_partial_final_over_settles_on_innings_completion_and_reconciles(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan, headers = await make_fan(name="Chase Fan")

    # 120 dots complete innings 1 at 20 overs; innings 2 opens with target 1.
    await deliver_sequence([DeliverySpec() for _ in range(120)])
    after_first = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers)
    ).json()
    assert after_first["cycle_number"] == 1
    assert after_first["innings_number"] == 2
    assert after_first["open_over"] == 1
    assert after_first["open_over_state"] == "open"
    assert after_first["total_points"] == 0

    past_innings = await _predict(client, headers, innings=1, over=1, bucket="0-5")
    assert past_innings.status_code == 409
    future_over = await _predict(client, headers, innings=2, over=2, bucket="0-5")
    assert future_over.status_code == 409
    submitted = await _predict(client, headers, innings=2, over=1, bucket="6-10")
    assert submitted.status_code == 200
    prediction_id = submitted.json()["id"]

    # Chase finishes on the first ball of over 1: partial over settles with the
    # 4 runs scored (boundary), bucket 0-5, and cycle 2 rolls over in one tx.
    final_ball = await deliver(DeliverySpec(batter_runs=4))
    assert final_ball.innings_completed is True
    assert final_ball.cycle_completed is True
    assert final_ball.new_cycle_number == 2

    scores = await _score_rows()
    assert len(scores) == 1
    score = scores[0]
    assert str(score.prediction_id) == prediction_id
    assert score.predicted_bucket == "6-10"
    assert score.actual_runs == 4
    assert score.actual_bucket == "0-5"
    assert score.points == 3
    assert score.is_exact is False
    assert score.is_correct is True

    board = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/leaderboard", headers=headers)
    ).json()
    assert board["total"] == 1
    assert board["entries"][0]["total_points"] == 3
    assert board["entries"][0]["predictions_made"] == 1
    assert board["entries"][0]["exact_predictions"] == 0
    assert board["entries"][0]["correct_predictions"] == 1
    assert board["entries"][0]["accuracy"] == 100.0

    state = (
        await client.get(f"/api/matches/{DEMO_MATCH_ID}/predictions", headers=headers)
    ).json()
    assert state["cycle_number"] == 2
    assert state["innings_number"] == 1
    assert state["open_over"] == 1
    assert state["history"] == []
    assert state["total_points"] == 3
    assert (
        len(
            [
                event
                for event in await _outbox_rows()
                if event.event_type == "leaderboard"
            ]
        )
        == 1
    )

    # Simulate a missed partial-over settlement; reconcile restores it once.
    async with get_session_factory()() as session:
        async with session.begin():
            await session.execute(delete(PredictionScore))
            await session.execute(
                delete(OutboxEvent).where(OutboxEvent.event_type == "leaderboard")
            )
            prediction = await session.get(Prediction, prediction_id)
            assert prediction is not None
            prediction.settled_at = None
    async with get_session_factory()() as session:
        async with session.begin():
            restored = await reconcile_unsettled_predictions(session, DEMO_MATCH_ID)
            again = await reconcile_unsettled_predictions(session, DEMO_MATCH_ID)
    assert restored == 1
    assert again == 0
    assert len(await _score_rows()) == 1
    assert (
        len(
            [
                event
                for event in await _outbox_rows()
                if event.event_type == "leaderboard"
            ]
        )
        == 1
    )
    restored_score = (await _score_rows())[0]
    assert restored_score.actual_runs == 4
    assert restored_score.points == 3


async def test_concurrent_duplicate_and_multi_user_predictions(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan_a, headers_a = await make_fan(name="Race A")

    duplicate_responses = await asyncio.gather(
        *(
            _predict(client, headers_a, innings=1, over=1, bucket="0-5")
            for _ in range(8)
        )
    )
    statuses = sorted(response.status_code for response in duplicate_responses)
    assert statuses == [200] + [409] * 7
    assert await _prediction_count() == 1

    other_fans = [await make_fan(name=f"Fan {index}") for index in range(5)]
    multi_responses = await asyncio.gather(
        *(
            _predict(client, headers, innings=1, over=1, bucket="6-10")
            for _, headers in other_fans
        )
    )
    assert [response.status_code for response in multi_responses] == [200] * 5
    assert await _prediction_count() == 6

    async with get_session_factory()() as session:
        user_ids = list(
            await session.scalars(
                select(Prediction.user_id).where(Prediction.over_number == 1)
            )
        )
    assert len(user_ids) == 6
    assert len(set(user_ids)) == 6
    assert fan_a.id in user_ids


async def test_prediction_and_first_delivery_serialize_on_shared_match_lock() -> None:
    await initialize_demo()
    user, _ = await make_fan(name="Lock Fan")
    factory = get_session_factory()

    # Delivery commits first while holding the match row lock; the prediction
    # waits, then sees the started over and is rejected as locked.
    async def predict_after_wait() -> str:
        async with factory() as session:
            try:
                await submit_prediction(
                    session,
                    DEMO_MATCH_ID,
                    user,
                    PredictionRequest(innings=1, over=1, bucket="0-5"),
                )
                await session.commit()
                return "accepted"
            except PredictionConflictError:
                await session.rollback()
                return "conflict"

    async with factory() as delivery_session:
        transaction = await delivery_session.begin()
        recorded = await record_delivery(
            delivery_session, DEMO_MATCH_ID, DeliverySpec()
        )
        assert recorded.over_number == 1
        waiting = asyncio.create_task(predict_after_wait())
        await asyncio.sleep(0.15)
        assert not waiting.done()
        await transaction.commit()
    assert await asyncio.wait_for(waiting, timeout=5.0) == "conflict"
    assert await _prediction_count() == 0
    assert len(await _score_rows()) == 0

    # Reverse order: prediction commits first while holding the lock; the
    # delivery waits and then persists safely after the prediction is valid.
    async with factory() as delivery_session:
        transaction = await delivery_session.begin()
        await submit_prediction(
            delivery_session,
            DEMO_MATCH_ID,
            user,
            PredictionRequest(innings=1, over=2, bucket="0-5"),
        )
        waiting_delivery = asyncio.create_task(_deliver_in_new_session(DeliverySpec()))
        await asyncio.sleep(0.15)
        assert not waiting_delivery.done()
        await transaction.commit()
    completed_delivery = await asyncio.wait_for(waiting_delivery, timeout=5.0)
    assert completed_delivery.over_number == 1
    assert await _prediction_count() == 1


async def _deliver_in_new_session(spec: DeliverySpec) -> Any:
    async with get_session_factory()() as session:
        async with session.begin():
            return await record_delivery(session, DEMO_MATCH_ID, spec)

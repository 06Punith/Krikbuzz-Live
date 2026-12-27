"""Grounded AI job worker (Phase 5).

Claims durable ``ai_jobs`` rows with ``FOR UPDATE SKIP LOCKED`` and a renewable
``locked_at`` lease, calls the grounded provider outside any database
transaction, then persists the result and its outbox event in one fenced
transaction. Provider failures or invalid output settle as labelled
deterministic fallbacks instead of blocking ball delivery.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.grounded import (
    GroundedProvider,
    GroundedProviderError,
    get_grounded_provider,
)
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.redis import close_redis, get_redis
from app.db.session import dispose_database, get_session_factory
from app.models.ai import AiCommentary, AiJob, InningsSummary
from app.models.scoring import OutboxEvent
from app.schemas.ai import CommentaryItem, InningsSummaryItem
from app.services.ai_grounding import (
    GroundedValidationError,
    fallback_commentary,
    fallback_summary,
    validate_commentary_text,
    validate_summary_highlights,
)
from app.services.ai_service import (
    CommentaryJobData,
    SummaryJobData,
    build_commentary_job_data,
    build_summary_job_data,
    commentary_event_payload,
    summary_event_payload,
)

logger = logging.getLogger(__name__)

AI_WORKER_HEARTBEAT_KEY = "krikbuzz:ai:heartbeat"
_HEARTBEAT_TTL_MS = 10_000
_MAX_BACKOFF_SECONDS = 300.0
_LEASE_EXPIRED_ERROR = "AI worker lease expired after max attempts"
_ERROR_MAX_LENGTH = 500

ProviderFactory = Callable[[], GroundedProvider]


@dataclass(slots=True)
class ClaimedJob:
    id: int
    kind: str
    match_id: str
    cycle_id: uuid.UUID
    ball_id: uuid.UUID | None
    innings_id: uuid.UUID | None
    attempts: int
    # Timestamp acts as the renewable lease fencing token for this claim.
    locked_at: datetime


@dataclass(frozen=True, slots=True)
class CommentaryOutcome:
    data: CommentaryJobData
    text: str
    provider: str
    model: str | None
    is_fallback: bool


@dataclass(frozen=True, slots=True)
class SummaryOutcome:
    data: SummaryJobData
    highlights: list[str]
    provider: str
    model: str | None
    is_fallback: bool


AiOutcome = CommentaryOutcome | SummaryOutcome


def _provider_label(provider: GroundedProvider) -> str:
    name = getattr(provider, "provider_name", "gemini")
    return "groq" if name == "groq" else "gemini"


def _provider_model(provider: GroundedProvider) -> str | None:
    model = getattr(provider, "model", None)
    if isinstance(model, str) and model.strip():
        return model.strip()[:120]
    return None


class AiWorker:
    """Claim and settle grounded AI jobs without holding DB locks on network I/O."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        redis: Redis,
        settings: Settings | None = None,
        provider_factory: ProviderFactory | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory
        self.redis = redis
        self.provider_factory: ProviderFactory = (
            provider_factory or get_grounded_provider
        )
        self.poll_interval = float(self.settings.ai_worker_poll_interval_seconds)
        self.lease_seconds = float(self.settings.ai_worker_lease_seconds)
        self.retry_seconds = float(self.settings.ai_worker_retry_seconds)
        self.max_attempts = int(self.settings.ai_worker_max_attempts)
        self._stop = asyncio.Event()
        self.processed = 0
        self.fallbacks = 0

    def request_stop(self) -> None:
        self._stop.set()

    async def _wait(self, seconds: float) -> None:
        if seconds <= 0:
            return
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except TimeoutError:
            return

    async def claim_next(self) -> ClaimedJob | None:
        """Claim one eligible job, reclaiming processing rows past their lease."""
        now = datetime.now(UTC)
        lease_cutoff = now - timedelta(seconds=self.lease_seconds)
        async with self.session_factory() as session:
            async with session.begin():
                # Expired jobs that exhausted their attempts fail permanently
                # instead of being reclaimed forever.
                await session.execute(
                    update(AiJob)
                    .where(
                        AiJob.status == "processing",
                        AiJob.locked_at.is_not(None),
                        AiJob.locked_at <= lease_cutoff,
                        AiJob.attempts >= self.max_attempts,
                    )
                    .values(
                        status="failed",
                        locked_at=None,
                        last_error=func.coalesce(
                            AiJob.last_error, _LEASE_EXPIRED_ERROR
                        ),
                        updated_at=now,
                    )
                )
                job = await session.scalar(
                    select(AiJob)
                    .where(
                        or_(
                            and_(
                                AiJob.status == "pending",
                                AiJob.available_at <= now,
                            ),
                            and_(
                                AiJob.status == "processing",
                                AiJob.locked_at.is_not(None),
                                AiJob.locked_at <= lease_cutoff,
                                AiJob.attempts < self.max_attempts,
                            ),
                        )
                    )
                    .order_by(AiJob.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if job is None:
                    return None
                job.status = "processing"
                job.attempts = job.attempts + 1
                job.locked_at = now
                job.updated_at = now
                return ClaimedJob(
                    id=job.id,
                    kind=job.kind,
                    match_id=job.match_id,
                    cycle_id=job.cycle_id,
                    ball_id=job.ball_id,
                    innings_id=job.innings_id,
                    attempts=job.attempts,
                    locked_at=now,
                )

    async def _renew_lease(self, claim: ClaimedJob) -> bool:
        now = datetime.now(UTC)
        async with self.session_factory() as session:
            async with session.begin():
                result = await session.execute(
                    update(AiJob)
                    .where(
                        AiJob.id == claim.id,
                        AiJob.status == "processing",
                        AiJob.locked_at == claim.locked_at,
                    )
                    .values(locked_at=now, updated_at=now)
                )
                if result.rowcount != 1:
                    return False
                claim.locked_at = now
                return True

    async def _load_and_generate(self, claim: ClaimedJob) -> AiOutcome:
        """Load controlled facts, call the provider, and validate/ground output."""
        async with self.session_factory() as session:
            commentary_data: CommentaryJobData | None = None
            summary_data: SummaryJobData | None = None
            if claim.kind == "commentary":
                if claim.ball_id is None:
                    raise RuntimeError("Commentary job is missing ball_id")
                commentary_data = await build_commentary_job_data(
                    session, claim.ball_id
                )
                facts = commentary_data.facts
            elif claim.kind == "innings_summary":
                if claim.innings_id is None:
                    raise RuntimeError("Summary job is missing innings_id")
                summary_data = await build_summary_job_data(session, claim.innings_id)
                facts = summary_data.facts
            else:
                raise RuntimeError(f"Unknown AI job kind {claim.kind!r}")

        # Provider construction/use happens outside any database transaction.
        try:
            provider = self.provider_factory()
            if commentary_data is not None:
                raw_commentary = await provider.commentary(facts)
                text = validate_commentary_text(raw_commentary, facts)
                return CommentaryOutcome(
                    data=commentary_data,
                    text=text,
                    provider=_provider_label(provider),
                    model=_provider_model(provider),
                    is_fallback=False,
                )
            assert summary_data is not None
            raw_highlights = await provider.summary(facts)
            highlights = validate_summary_highlights(raw_highlights, facts)
            return SummaryOutcome(
                data=summary_data,
                highlights=highlights,
                provider=_provider_label(provider),
                model=_provider_model(provider),
                is_fallback=False,
            )
        except (GroundedProviderError, GroundedValidationError) as exc:
            logger.warning(
                "AI job %s (%s) provider fallback (%s)",
                claim.id,
                claim.kind,
                type(exc).__name__,
            )
            return self._fallback_outcome(claim, commentary_data, summary_data, facts)
        except Exception as exc:
            # Any provider failure must still yield labelled factual text; AI
            # output can never block persisted ball delivery.
            logger.warning(
                "AI job %s (%s) unexpected provider failure, using fallback (%s)",
                claim.id,
                claim.kind,
                type(exc).__name__,
            )
            return self._fallback_outcome(claim, commentary_data, summary_data, facts)

    def _fallback_outcome(
        self,
        claim: ClaimedJob,
        commentary_data: CommentaryJobData | None,
        summary_data: SummaryJobData | None,
        facts: dict[str, Any],
    ) -> AiOutcome:
        logger.info(
            "AI job %s (%s) settled with deterministic fallback",
            claim.id,
            claim.kind,
        )
        if commentary_data is not None:
            return CommentaryOutcome(
                data=commentary_data,
                text=fallback_commentary(facts),
                provider="fallback",
                model=None,
                is_fallback=True,
            )
        assert summary_data is not None
        return SummaryOutcome(
            data=summary_data,
            highlights=fallback_summary(facts),
            provider="fallback",
            model=None,
            is_fallback=True,
        )

    async def _persist_result(self, claim: ClaimedJob, outcome: AiOutcome) -> bool:
        """Persist result + outbox event and complete the job in one fenced tx."""
        now = datetime.now(UTC)
        async with self.session_factory() as session:
            async with session.begin():
                job = await session.scalar(
                    select(AiJob).where(AiJob.id == claim.id).with_for_update()
                )
                if (
                    job is None
                    or job.status != "processing"
                    or job.locked_at != claim.locked_at
                ):
                    logger.warning(
                        "AI job %s lost its lease before persistence; result discarded",
                        claim.id,
                    )
                    return False

                if isinstance(outcome, CommentaryOutcome):
                    data = outcome.data
                    commentary_id = uuid.uuid4()
                    inserted_id = await session.scalar(
                        pg_insert(AiCommentary)
                        .values(
                            id=commentary_id,
                            match_id=data.match_id,
                            cycle_id=data.cycle_id,
                            ball_id=data.ball_id,
                            innings_id=data.innings_id,
                            innings_number=data.innings_number,
                            over_number=data.over_number,
                            delivery_in_over=data.delivery_in_over,
                            seq=data.seq,
                            text=outcome.text,
                            provider=outcome.provider,
                            model=outcome.model,
                            is_fallback=outcome.is_fallback,
                            created_at=now,
                        )
                        .on_conflict_do_nothing()
                        .returning(AiCommentary.id)
                    )
                    if inserted_id is not None:
                        commentary_item = CommentaryItem(
                            id=commentary_id,
                            match_id=data.match_id,
                            cycle_id=data.cycle_id,
                            cycle_number=data.cycle_number,
                            ball_id=data.ball_id,
                            innings_id=data.innings_id,
                            innings_number=data.innings_number,
                            over_number=data.over_number,
                            delivery_in_over=data.delivery_in_over,
                            seq=data.seq,
                            text=outcome.text,
                            provider=outcome.provider,
                            model=outcome.model,
                            is_fallback=outcome.is_fallback,
                            created_at=now,
                        )
                        session.add(
                            OutboxEvent(
                                match_id=data.match_id,
                                cycle_id=data.cycle_id,
                                ball_id=None,
                                seq=None,
                                event_type="commentary",
                                payload=commentary_event_payload(commentary_item),
                            )
                        )
                else:
                    summary_data = outcome.data
                    summary_id = uuid.uuid4()
                    inserted_id = await session.scalar(
                        pg_insert(InningsSummary)
                        .values(
                            id=summary_id,
                            match_id=summary_data.match_id,
                            cycle_id=summary_data.cycle_id,
                            innings_id=summary_data.innings_id,
                            innings_number=summary_data.innings_number,
                            highlights=outcome.highlights,
                            provider=outcome.provider,
                            model=outcome.model,
                            is_fallback=outcome.is_fallback,
                            created_at=now,
                        )
                        .on_conflict_do_nothing()
                        .returning(InningsSummary.id)
                    )
                    if inserted_id is not None:
                        summary_item = InningsSummaryItem(
                            id=summary_id,
                            match_id=summary_data.match_id,
                            cycle_id=summary_data.cycle_id,
                            cycle_number=summary_data.cycle_number,
                            innings_id=summary_data.innings_id,
                            innings_number=summary_data.innings_number,
                            highlights=outcome.highlights,
                            provider=outcome.provider,
                            model=outcome.model,
                            is_fallback=outcome.is_fallback,
                            created_at=now,
                        )
                        session.add(
                            OutboxEvent(
                                match_id=summary_data.match_id,
                                cycle_id=summary_data.cycle_id,
                                ball_id=None,
                                seq=None,
                                event_type="innings_summary",
                                payload=summary_event_payload(summary_item),
                            )
                        )

                job.status = "completed"
                job.locked_at = None
                job.last_error = None
                job.updated_at = now
                return True

    async def _record_failure(self, claim: ClaimedJob, exc: Exception) -> None:
        error_text = f"{type(exc).__name__}: {exc}"[:_ERROR_MAX_LENGTH]
        now = datetime.now(UTC)
        async with self.session_factory() as session:
            async with session.begin():
                job = await session.scalar(
                    select(AiJob).where(AiJob.id == claim.id).with_for_update()
                )
                if (
                    job is None
                    or job.status != "processing"
                    or job.locked_at != claim.locked_at
                ):
                    return
                job.last_error = error_text
                job.locked_at = None
                job.updated_at = now
                if job.attempts >= self.max_attempts:
                    job.status = "failed"
                    logger.error(
                        "AI job %s (%s) failed permanently after %s attempt(s)",
                        claim.id,
                        claim.kind,
                        job.attempts,
                    )
                else:
                    job.status = "pending"
                    delay = min(
                        self.retry_seconds * (2 ** (max(job.attempts, 1) - 1)),
                        _MAX_BACKOFF_SECONDS,
                    )
                    job.available_at = now + timedelta(seconds=delay)
                    logger.warning(
                        "AI job %s (%s) failed on attempt %s; retrying in %.1fs",
                        claim.id,
                        claim.kind,
                        job.attempts,
                        delay,
                    )

    async def process_claim(self, claim: ClaimedJob) -> bool:
        """Run one claimed job while renewing its lease in the background."""

        async def keep_lease() -> None:
            interval = max(self.lease_seconds / 3.0, 0.5)
            while True:
                await asyncio.sleep(interval)
                try:
                    if not await self._renew_lease(claim):
                        return
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.warning(
                        "AI worker lease renewal failed for job %s", claim.id
                    )

        renewal = asyncio.create_task(keep_lease())
        try:
            outcome = await self._load_and_generate(claim)
        except asyncio.CancelledError:
            renewal.cancel()
            await asyncio.gather(renewal, return_exceptions=True)
            raise
        except Exception as exc:
            renewal.cancel()
            await asyncio.gather(renewal, return_exceptions=True)
            logger.warning(
                "AI job %s (%s) processing error (%s)",
                claim.id,
                claim.kind,
                type(exc).__name__,
            )
            await self._record_failure(claim, exc)
            return False
        # Stop renewing before the final fenced persistence transaction so the
        # lease token cannot change mid-check.
        renewal.cancel()
        await asyncio.gather(renewal, return_exceptions=True)
        try:
            persisted = await self._persist_result(claim, outcome)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "AI job %s (%s) persistence error (%s)",
                claim.id,
                claim.kind,
                type(exc).__name__,
            )
            await self._record_failure(claim, exc)
            return False
        if persisted:
            self.processed += 1
            if outcome.is_fallback:
                self.fallbacks += 1
            logger.info(
                "AI job %s (%s) completed via %s",
                claim.id,
                claim.kind,
                outcome.provider,
            )
        return persisted

    async def process_next(self) -> bool:
        claim = await self.claim_next()
        if claim is None:
            return False
        await self.process_claim(claim)
        return True

    async def _touch_heartbeat(self) -> None:
        try:
            await self.redis.set(
                AI_WORKER_HEARTBEAT_KEY,
                str(self.processed),
                px=_HEARTBEAT_TTL_MS,
            )
        except RedisError as exc:
            logger.warning("AI worker heartbeat failed (%s)", type(exc).__name__)

    async def run(self) -> int:
        """Process jobs continuously until :meth:`request_stop` is called."""
        while not self._stop.is_set():
            try:
                did_work = await self.process_next()
                await self._touch_heartbeat()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "AI worker loop failed; retrying in %.1fs", self.retry_seconds
                )
                await self._wait(self.retry_seconds)
                continue
            if did_work:
                await asyncio.sleep(0)
                continue
            await self._wait(self.poll_interval)
        return self.processed


async def _main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    worker = AiWorker(
        session_factory=get_session_factory(),
        redis=get_redis(),
        settings=settings,
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.request_stop)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_: worker.request_stop())

    logger.info(
        "Starting grounded AI worker (poll=%.2fs, lease=%.1fs, max_attempts=%s)",
        settings.ai_worker_poll_interval_seconds,
        settings.ai_worker_lease_seconds,
        settings.ai_worker_max_attempts,
    )
    try:
        await worker.run()
    finally:
        logger.info(
            "Grounded AI worker stopped after %s completed job(s) (%s fallback)",
            worker.processed,
            worker.fallbacks,
        )
        await close_redis()
        await dispose_database()


def main() -> None:
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

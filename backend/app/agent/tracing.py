import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import run_id_ctx
from app.models.clinic import AgentRun, AgentStep


@dataclass
class StepMetric:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    output_json: dict[str, Any] | None = None
    error: str | None = None


class Tracer:
    def __init__(self, db: AsyncSession, conversation_id: uuid.UUID, user_message_id: uuid.UUID) -> None:
        self.db = db
        self.run_id = uuid.uuid4()
        self.conversation_id = conversation_id
        self.user_message_id = user_message_id
        self._step_index = 0
        self._start = time.perf_counter()
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_cost_usd = 0.0
        self._token = run_id_ctx.set(str(self.run_id))

        self.run = AgentRun(
            id=self.run_id,
            conversation_id=conversation_id,
            user_message_id=user_message_id,
            status="ok",
        )
        self.db.add(self.run)

    @asynccontextmanager
    async def step(self, kind: str, name: str, input_json: dict[str, Any] | None = None):
        idx = self._step_index
        self._step_index += 1
        t0 = time.perf_counter()
        metric = StepMetric()
        try:
            yield metric
        except Exception as exc:
            metric.error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            self.total_prompt_tokens += metric.prompt_tokens
            self.total_completion_tokens += metric.completion_tokens
            self.total_cost_usd += metric.cost_usd
            self.db.add(
                AgentStep(
                    id=uuid.uuid4(),
                    run_id=self.run_id,
                    step_index=idx,
                    kind=kind,
                    name=name,
                    input_json=input_json,
                    output_json=metric.output_json,
                    latency_ms=latency_ms,
                    prompt_tokens=metric.prompt_tokens,
                    completion_tokens=metric.completion_tokens,
                    cost_usd=Decimal(str(round(metric.cost_usd, 6))),
                    error=metric.error,
                )
            )

    async def finalize(self, status: str = "ok", error: str | None = None) -> None:
        self.run.status = status
        self.run.error = error
        self.run.latency_ms = int((time.perf_counter() - self._start) * 1000)
        self.run.prompt_tokens = self.total_prompt_tokens
        self.run.completion_tokens = self.total_completion_tokens
        self.run.cost_usd = Decimal(str(round(self.total_cost_usd, 6)))
        await self.db.commit()
        run_id_ctx.reset(self._token)

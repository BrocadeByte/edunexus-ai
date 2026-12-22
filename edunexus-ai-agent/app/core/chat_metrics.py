"""请求级计时，只记录计数、耗时和固定阶段名，不收集问题、工具参数或回答。"""

from asyncio import CancelledError
from contextlib import contextmanager
from dataclasses import dataclass, field
from time import perf_counter


@dataclass
class ChatMetrics:
    started: float = field(default_factory=perf_counter)
    first_text_ms: float | None = None
    chunks: int = 0
    redis_checks: int = 0
    durations: dict[str, float] = field(default_factory=dict)
    calls: dict[str, int] = field(default_factory=dict)
    failures: dict[str, int] = field(default_factory=dict)

    def elapsed(self):
        return round((perf_counter() - self.started) * 1000, 2)

    def chunk(self):
        if self.first_text_ms is None:
            self.first_text_ms = self.elapsed()
        self.chunks += 1

    def record(self, name, duration_ms, failed=False):
        self.durations[name] = self.durations.get(name, 0) + duration_ms
        self.calls[name] = self.calls.get(name, 0) + 1
        if failed:
            self.failures[name] = self.failures.get(name, 0) + 1

    @contextmanager
    def stage(self, name):
        started = perf_counter()
        failed = False
        try:
            yield
        except (CancelledError, GeneratorExit):
            raise
        except Exception:
            failed = True
            raise
        finally:
            self.record(name, (perf_counter() - started) * 1000, failed)

    def fields(self):
        return dict(
            total_ms=self.elapsed(),
            first_text_ms=self.first_text_ms,
            chunks=self.chunks,
            redis_checks=self.redis_checks,
            stage_calls=self.calls,
            stage_failures=self.failures,
            stage_ms={k: round(v, 2) for k, v in self.durations.items()},
        )

"""Unit-Tests für den Microbatcher – ohne echtes Modell (Fake-Classifier).

Ausführen:  cd classifier && python -m pytest -q
"""
import asyncio
import time

import pytest

from app.batcher import MicroBatcher, QueueFullError


class FakeClassifier:
    def __init__(self, fail: bool = False) -> None:
        self.batches: list[list[str]] = []
        self.fail = fail

    def __call__(self, comments: list[str]) -> list[tuple[str, float]]:
        self.batches.append(list(comments))
        if self.fail:
            raise RuntimeError("Modell kaputt")
        return [("Zustimmung", 0.9) for _ in comments]


async def _submit_all(batcher: MicroBatcher, n: int):
    return await asyncio.gather(*(batcher.submit(f"Kommentar {i}") for i in range(n)))


def test_window_trigger_batches_three_comments():
    """3 Kommentare < max -> Fenster läuft ab -> ein Batch mit 3."""

    async def scenario():
        fake = FakeClassifier()
        b = MicroBatcher(fake, window_ms=100, max_batch_size=8, max_queue_size=64)
        b.start()
        t0 = time.perf_counter()
        results = await _submit_all(b, 3)
        elapsed = time.perf_counter() - t0
        await b.stop()
        return fake, results, elapsed

    fake, results, elapsed = asyncio.run(scenario())
    assert [len(x) for x in fake.batches] == [3]
    assert results == [("Zustimmung", 0.9)] * 3
    assert elapsed >= 0.09  # hat auf das Fenster gewartet


def test_max_size_trigger_does_not_wait_for_window():
    """8 Kommentare = max -> Batch startet sofort, nicht erst nach 5 s Fenster."""

    async def scenario():
        fake = FakeClassifier()
        b = MicroBatcher(fake, window_ms=5000, max_batch_size=8, max_queue_size=64)
        b.start()
        t0 = time.perf_counter()
        await _submit_all(b, 8)
        elapsed = time.perf_counter() - t0
        await b.stop()
        return fake, elapsed

    fake, elapsed = asyncio.run(scenario())
    assert [len(x) for x in fake.batches] == [8]
    assert elapsed < 1.0


def test_overflow_is_split_into_max_size_batches():
    async def scenario():
        fake = FakeClassifier()
        b = MicroBatcher(fake, window_ms=50, max_batch_size=8, max_queue_size=64)
        b.start()
        await _submit_all(b, 10)
        await b.stop()
        return fake

    fake = asyncio.run(scenario())
    assert [len(x) for x in fake.batches] == [8, 2]


def test_full_queue_rejects_immediately():
    async def scenario():
        b = MicroBatcher(FakeClassifier(), window_ms=50, max_batch_size=8, max_queue_size=2)
        # Worker NICHT gestartet -> Queue leert sich nicht
        tasks = [asyncio.create_task(b.submit(f"k{i}")) for i in range(2)]
        await asyncio.sleep(0)
        with pytest.raises(QueueFullError):
            await b.submit("zu viel")
        for t in tasks:
            t.cancel()

    asyncio.run(scenario())


def test_model_error_is_propagated_to_all_requests():
    async def scenario():
        b = MicroBatcher(FakeClassifier(fail=True), window_ms=50, max_batch_size=8, max_queue_size=64)
        b.start()
        results = await asyncio.gather(
            *(b.submit(f"k{i}") for i in range(3)), return_exceptions=True
        )
        await b.stop()
        return results

    results = asyncio.run(scenario())
    assert all(isinstance(r, RuntimeError) for r in results)

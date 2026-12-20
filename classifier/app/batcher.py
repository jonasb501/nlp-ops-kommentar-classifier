"""Microbatcher: sammelt Kommentare kurz und klassifiziert sie gemeinsam.

Ablauf (ein Hintergrund-Task):
  1. Warten, bis der erste Kommentar in der Queue liegt  -> Zeitfenster startet.
  2. Weitere Kommentare einsammeln, bis
       a) MAX_BATCH_SIZE erreicht ist      (Trigger "max_size") oder
       b) BATCH_WINDOW_MS abgelaufen ist   (Trigger "window").
  3. Batch in einem Thread klassifizieren (Event-Loop bleibt frei für neue Requests).
  4. Resultate an die wartenden Futures der Requests verteilen; Fehler an alle propagieren.
"""
import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from app import metrics

log = logging.getLogger(__name__)

ClassifyFn = Callable[[list[str]], list[tuple[str, float]]]


class QueueFullError(Exception):
    """Queue ist voll -> Request wird abgelehnt (HTTP 429)."""


@dataclass
class _Item:
    comment: str
    future: asyncio.Future
    enqueued_at: float = field(default_factory=time.perf_counter)


class MicroBatcher:
    def __init__(
        self,
        classify_fn: ClassifyFn,
        window_ms: int,
        max_batch_size: int,
        max_queue_size: int,
    ) -> None:
        self._classify_fn = classify_fn
        self._window_s = window_ms / 1000
        self._max_batch_size = max_batch_size
        self._queue: asyncio.Queue[_Item] = asyncio.Queue(maxsize=max_queue_size)
        self._worker: asyncio.Task | None = None

    # --- Lebenszyklus --------------------------------------------------------------------
    def start(self) -> None:
        if self._worker is None:
            self._worker = asyncio.create_task(self._run(), name="microbatcher")

    async def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass
            self._worker = None

    # --- API für die Endpoints -----------------------------------------------------------
    async def submit(self, comment: str) -> tuple[str, float]:
        """Legt einen Kommentar in die Queue und wartet auf sein Resultat."""
        future = asyncio.get_running_loop().create_future()
        try:
            # put_nowait statt await put: bei voller Queue sofort ablehnen (Admission Control)
            self._queue.put_nowait(_Item(comment=comment, future=future))
        except asyncio.QueueFull:
            metrics.COMMENTS_REJECTED.inc()
            raise QueueFullError from None
        metrics.QUEUE_SIZE.set(self._queue.qsize())
        return await future

    # --- Hintergrund-Worker --------------------------------------------------------------
    async def _collect_batch(self) -> tuple[list[_Item], str]:
        loop = asyncio.get_running_loop()
        batch = [await self._queue.get()]
        deadline = loop.time() + self._window_s  # Fenster startet mit dem ersten Kommentar
        while len(batch) < self._max_batch_size:
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                batch.append(await asyncio.wait_for(self._queue.get(), remaining))
            except asyncio.TimeoutError:
                break
        trigger = "max_size" if len(batch) >= self._max_batch_size else "window"
        return batch, trigger

    async def _run(self) -> None:
        while True:
            batch, trigger = await self._collect_batch()
            metrics.QUEUE_SIZE.set(self._queue.qsize())

            started = time.perf_counter()
            for item in batch:
                metrics.BATCH_WAIT_TIME.observe(started - item.enqueued_at)
            metrics.BATCH_SIZE.observe(len(batch))
            metrics.BATCHES_BY_TRIGGER.labels(trigger=trigger).inc()

            try:
                # CPU-bound -> in Thread auslagern, sonst blockiert der Event-Loop (D1)
                results = await asyncio.to_thread(
                    self._classify_fn, [item.comment for item in batch]
                )
            except Exception as exc:  # noqa: BLE001 – Fehler an alle Requests weitergeben
                log.exception("Batch mit %d Kommentaren fehlgeschlagen", len(batch))
                metrics.BATCH_ERRORS.inc()
                for item in batch:
                    if not item.future.done():
                        item.future.set_exception(exc)
                continue
            finally:
                metrics.BATCH_INFERENCE_DURATION.observe(time.perf_counter() - started)

            metrics.BATCHES_PROCESSED.inc()
            metrics.COMMENTS_CLASSIFIED.inc(len(batch))
            log.info("Batch: %d Kommentare (Trigger: %s)", len(batch), trigger)
            for item, (label, score) in zip(batch, results):
                metrics.COMMENTS_BY_LABEL.labels(label=label).inc()
                if not item.future.done():  # Client könnte inzwischen abgebrochen haben
                    item.future.set_result((label, score))

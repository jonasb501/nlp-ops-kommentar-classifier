"""HTTP-Service: POST /classify, GET /health, GET /metrics."""
import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from app import metrics
from app.batcher import MicroBatcher, QueueFullError
from app.config import BATCH_WINDOW_MS, LABELS, MAX_BATCH_SIZE, MAX_QUEUE_SIZE, MODEL_ID
from app.model import classifier

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # HF-Download-Requests nicht einzeln loggen

batcher = MicroBatcher(
    classify_fn=classifier.classify_batch,
    window_ms=BATCH_WINDOW_MS,
    max_batch_size=MAX_BATCH_SIZE,
    max_queue_size=MAX_QUEUE_SIZE,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await asyncio.to_thread(classifier.load)  # Modell einmal beim Start laden
    batcher.start()
    yield
    await batcher.stop()


app = FastAPI(title="30Sekunden Kommentar-Classifier", lifespan=lifespan)


class ClassifyRequest(BaseModel):
    comment: str = Field(min_length=1, max_length=2000)


class ClassifyResponse(BaseModel):
    comment: str
    label: str
    score: float


@app.post("/classify", response_model=ClassifyResponse)
async def classify(req: ClassifyRequest) -> ClassifyResponse:
    started = time.perf_counter()
    try:
        label, score = await batcher.submit(req.comment)
    except QueueFullError:
        raise HTTPException(
            status_code=429,
            detail="Queue voll – bitte später erneut versuchen",
            headers={"Retry-After": "1"},
        ) from None
    metrics.REQUEST_DURATION.observe(time.perf_counter() - started)
    return ClassifyResponse(comment=req.comment, label=label, score=round(score, 4))


@app.get("/metrics", include_in_schema=False)
async def prometheus_metrics() -> Response:
    """Prometheus-Textformat. Eigene Route statt app.mount(make_asgi_app()): ein Mount
    antwortet nur unter /metrics/ und leitet GET /metrics per 307 um."""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok" if classifier.ready else "loading",
        "model": MODEL_ID,
        "labels": list(LABELS),
        "batch_window_ms": BATCH_WINDOW_MS,
        "max_batch_size": MAX_BATCH_SIZE,
    }

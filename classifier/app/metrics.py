"""Prometheus-Metriken des Classifier-Service.

Buckets sind bewusst selbst gesetzt: Die Default-Buckets (bis 10 s) passen weder zu
Batchgrössen (1..8) noch zu CPU-Inference-Zeiten (Lektion aus D2, Übung 2).
"""
from prometheus_client import Counter, Gauge, Histogram

from app.config import LABELS, MAX_BATCH_SIZE

# --- Pflicht-Metriken laut Aufgabenblatt -------------------------------------------------
COMMENTS_CLASSIFIED = Counter(
    "comments_classified_total", "Anzahl klassifizierter Kommentare"
)
BATCHES_PROCESSED = Counter(
    "batches_processed_total", "Anzahl verarbeiteter Microbatches"
)
BATCH_SIZE = Histogram(
    "batch_size",
    "Grösse der verarbeiteten Batches",
    buckets=list(range(1, MAX_BATCH_SIZE + 1)),
)
BATCH_INFERENCE_DURATION = Histogram(
    "batch_inference_duration_seconds",
    "Dauer der Modell-Inference pro Batch",
    buckets=(0.1, 0.25, 0.5, 1, 1.5, 2, 3, 4, 5, 7.5, 10, 15, 20, 30, 60),
)
BATCH_WAIT_TIME = Histogram(
    "batch_wait_time_seconds",
    "Wartezeit eines Kommentars in der Queue bis zum Start seines Batches",
    buckets=(0.01, 0.05, 0.1, 0.15, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60),
)
QUEUE_SIZE = Gauge(
    "microbatch_queue_size", "Aktuelle Anzahl wartender Kommentare in der Queue"
)
COMMENTS_BY_LABEL = Counter(
    "comments_classified_by_label_total",
    "Verteilung der vorhergesagten Labels",
    ["label"],
)

# --- Zusatz-Metriken (helfen beim Erklären des Verhaltens) -------------------------------
REQUEST_DURATION = Histogram(
    "classify_request_duration_seconds",
    "End-to-End-Latenz von POST /classify (Wartezeit + Inference)",
    buckets=(0.1, 0.25, 0.5, 1, 2, 3, 5, 7.5, 10, 15, 20, 30, 45, 60, 90, 120),
)
BATCHES_BY_TRIGGER = Counter(
    "batches_by_trigger_total",
    "Was hat den Batch ausgelöst: Zeitfenster oder maximale Batch-Grösse",
    ["trigger"],
)
COMMENTS_REJECTED = Counter(
    "comments_rejected_total", "Wegen voller Queue abgelehnte Kommentare (HTTP 429)"
)
BATCH_ERRORS = Counter("batch_errors_total", "Fehlgeschlagene Batches")

# Label-Serien vorab mit 0 anlegen, damit alle Labels im Dashboard sichtbar sind.
for _name in LABELS:
    COMMENTS_BY_LABEL.labels(label=_name)
for _trigger in ("window", "max_size"):
    BATCHES_BY_TRIGGER.labels(trigger=_trigger)

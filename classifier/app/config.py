"""Zentrale Konfiguration – alles per Umgebungsvariable überschreibbar (siehe docker-compose.yml)."""
import os

MODEL_ID = os.getenv("MODEL_ID", "facebook/bart-large-mnli")

# Microbatching: Batch startet, sobald das Fenster abgelaufen ODER die Maximalgrösse erreicht ist.
BATCH_WINDOW_MS = int(os.getenv("BATCH_WINDOW_MS", "200"))
MAX_BATCH_SIZE = int(os.getenv("MAX_BATCH_SIZE", "8"))

# Admission Control: Ist die Queue voll, antwortet der Service sofort mit 429 statt endlos zu warten.
MAX_QUEUE_SIZE = int(os.getenv("MAX_QUEUE_SIZE", "32"))

# 0 = PyTorch-Default (alle Kerne)
TORCH_NUM_THREADS = int(os.getenv("TORCH_NUM_THREADS", "0"))

# Kommentar-Labels: Anzeigename (Response + Prometheus-Label) -> Hypothese für das NLI-Modell.
# bart-large-mnli ist auf englischem MNLI trainiert. Ganze englische Hypothesen-Sätze
# funktionieren deutlich zuverlässiger als deutsche Einzelwörter. Deshalb template "{}".
LABELS: dict[str, str] = {
    "sachliche Kritik": "This comment criticizes something in a factual way.",
    "Zustimmung": "This comment agrees with the article.",
    "Sarkasmus oder Ironie": "This comment is sarcastic or ironic.",
    "Off-Topic-Kommentar": "This comment is off-topic.",
    "Empörung oder Rant": "This comment is an angry rant.",
    "Desinformation oder Verschwörung": "This comment spreads misinformation or a conspiracy theory.",
}
HYPOTHESIS_TEMPLATE = "{}"

# 30Sekunden – Kommentar-Classifier

NLP-Inference-Service für die fiktive Online-Zeitung **30Sekunden** (Truemedia). Er sortiert Leserkommentare per **Zero-Shot Classification** (`facebook/bart-large-mnli`) in eigene Kategorien. Die Kommentare werden dabei per **Microbatching** gebündelt. Den Betrieb überwachen **Prometheus** und **Grafana**.

Projektaufgabe CAS AI Operations, Modul NLP Operations.

---

## Projektstruktur

```
Projekt_Kommentar_Classifier/
├── docker-compose.yml            # classifier-service, prometheus, grafana (+ k6 mit --profile load)
├── classifier/
│   ├── Dockerfile                # Python 3.12 slim, CPU-only Torch
│   ├── requirements.txt
│   ├── app/
│   │   ├── config.py             # Labels, Batch-Fenster, Batch-Grösse, Queue-Grösse
│   │   ├── model.py              # Zero-Shot-Pipeline (bart-large-mnli)
│   │   ├── batcher.py            # Microbatcher (Zeitfenster ODER max. Batch-Grösse)
│   │   ├── metrics.py            # Prometheus-Metriken
│   │   └── main.py               # FastAPI: POST /classify, GET /health, GET /metrics
│   └── tests/test_batcher.py     # Unit-Tests Microbatcher (ohne Modell)
├── prometheus/prometheus.yml     # Scrape-Konfiguration
├── grafana/
│   ├── provisioning/             # Datasource + Dashboard werden automatisch geladen
│   └── dashboards/kommentar_classifier.json   # Dashboard-Export
├── loadtest/
│   ├── classify.js               # k6-Loadtest (konstante Ankunftsrate)
│   └── comments.json             # 16 Beispielkommentare
├── scripts/smoke_test.sh         # Schnelltest beider Batch-Trigger
└── docs/                         # Screenshot für die Abgabe
```

---

## Starten

Voraussetzung: Docker Desktop. Beim **ersten** Start lädt der Service das Modell herunter (ca. 1.6 GB, Volume `hf-cache`). Das dauert je nach Leitung einige Minuten. Danach startet er in wenigen Sekunden.

```bash
docker compose up -d --build
docker compose logs -f classifier-service     # warten auf "Modell bereit."
```

| Dienst | URL |
|---|---|
| Classifier API (Swagger UI) | http://localhost:8080/docs |
| Metriken (Prometheus-Format) | http://localhost:8080/metrics/ |
| Prometheus | http://localhost:9090 (Status → Targets: `classifier` = UP) |
| Grafana | http://localhost:3000/d/kommentar-classifier → Dashboard **30Sekunden – Kommentar-Classifier** (ohne Login lesbar, zum Bearbeiten: admin / admin, Passwort via `GRAFANA_ADMIN_PASSWORD` in `.env` änderbar) |

Stoppen: `docker compose down`. Mit `-v` wird auch der Modell-Cache gelöscht.

## Testen

**Einzelner Kommentar:**

```bash
curl -X POST http://localhost:8080/classify \
  -H 'Content-Type: application/json' \
  -d '{"comment": "Ich habe den Artikel nicht gelesen, aber ich bin trotzdem dagegen."}'
# {"comment": "...", "label": "...", "score": 0.52}
```

**Smoke-Test:** Löst beide Batch-Trigger aus und zeigt danach die Metriken.

```bash
./scripts/smoke_test.sh
docker compose logs classifier-service | grep "Batch:"
# Batch: 3 Kommentare (Trigger: window)
# Batch: 8 Kommentare (Trigger: max_size)
# Batch: 2 Kommentare (Trigger: window)
```

**Loadtest:** Rund 5 Minuten mit k6. Danach den Screenshot vom Dashboard machen.

```bash
docker compose --profile load run --rm k6
docker compose --profile load run --rm -e PEAK_RATE=5 k6   # stärkere Überlast
```

**Unit-Tests** für den Microbatcher laufen ohne Modell und ohne Docker:

```bash
cd classifier
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
```

---

## Kommentar-Labels

| Label (Response) | Hypothese ans Modell |
|---|---|
| sachliche Kritik | This comment criticizes something in a factual way. |
| Zustimmung | This comment agrees with the article. |
| Sarkasmus oder Ironie | This comment is sarcastic or ironic. |
| Off-Topic-Kommentar | This comment is off-topic. |
| Empörung oder Rant | This comment is an angry rant. |
| Desinformation oder Verschwörung | This comment spreads misinformation or a conspiracy theory. |

**So funktioniert Zero-Shot:** `bart-large-mnli` ist ein NLI-Modell (Natural Language Inference). Es prüft für jedes Paar aus Kommentar und Hypothese, ob die Hypothese aus dem Kommentar folgt. Das Label mit der höchsten Wahrscheinlichkeit gewinnt. Ein eigenes Training braucht es dafür nicht. Die Labels lassen sich in [classifier/app/config.py](classifier/app/config.py) anpassen.

**Warum englische Hypothesen:** Das Modell ist auf englischem MNLI trainiert. An den 16 Beispielkommentaren erreichten drei Varianten folgende Treffer:

| Variante | Treffer |
|---|---|
| ganze englische Sätze (gewählt) | 7/16 |
| englische Stichworte | 4/16 |
| deutsche Labels mit „Dieser Kommentar ist {}.“ | 3/16 |

Die Response zeigt trotzdem die deutschen Anzeigenamen. Für eine echte Qualitätssteigerung bräuchte es ein mehrsprachiges NLI-Modell (z. B. XLM-RoBERTa-XNLI). Die Aufgabe gibt `bart-large-mnli` aber vor.

---

## Wie Microbatching umgesetzt wurde

Umgesetzt in [classifier/app/batcher.py](classifier/app/batcher.py).

1. `POST /classify` legt den Kommentar zusammen mit einem `asyncio.Future` in eine `asyncio.Queue` und wartet auf dieses Future.
2. Ein **Hintergrund-Task** wartet auf den ersten Kommentar. Damit **startet das Zeitfenster** (`BATCH_WINDOW_MS`, Standard 200 ms).
3. Danach sammelt er weitere Kommentare, bis eine von zwei Bedingungen eintritt:
   - die **maximale Batch-Grösse** ist erreicht (`MAX_BATCH_SIZE`, Standard 8). Der Batch startet dann **sofort** (Trigger `max_size`).
   - das **Zeitfenster ist abgelaufen**. Der Batch startet mit dem, was da ist (Trigger `window`).
4. Der Batch wird in **einem** Pipeline-Aufruf klassifiziert. Bei 8 Kommentaren × 6 Labels sind das 48 NLI-Paare in einem Forward Pass. Der Aufruf läuft per `asyncio.to_thread` in einem Thread, damit der Event-Loop währenddessen neue Requests annehmen kann.
5. Jedes Resultat geht an das passende Future, der Request bekommt seine Antwort. Schlägt ein Batch fehl, erhalten alle Requests im Batch den Fehler.
6. **Admission Control:** Die Queue ist begrenzt (`MAX_QUEUE_SIZE`, Standard 32). Ist sie voll, antwortet der Service sofort mit **HTTP 429** und `Retry-After`. Dafür sorgt `put_nowait` statt `await put`. So wartet ein Request bei Überlast nicht endlos.

Alle Parameter lassen sich als Umgebungsvariablen in `docker-compose.yml` setzen.

**Kapazität und Dimensionierung (gemessen auf einem Laptop mit 8 CPU-Kernen, ohne GPU):**
- Ein voller 8er-Batch (8 × 6 = 48 NLI-Paare) dauert etwa **5 s**. Daraus ergibt sich eine maximale Verarbeitungsrate von **~1.6 Kommentaren/s**.
- Die Queue-Grösse folgt aus Little's Law: L = λ · W ≈ 1.6/s × 20 s ≈ **32**. Damit wartet ein Kommentar höchstens etwa 20 s, alles darüber wird sofort mit 429 abgelehnt.
- Ein erster Loadtest mit 8 Kommentaren/s (5× Kapazität) und Queue 256 zeigt, warum das nötig ist:
  - Die Queue lief voll.
  - Viele Requests liefen in den Client-Timeout, statt früh eine klare 429 zu bekommen.
- Der Loadtest geht deshalb jetzt bis **3 Kommentare/s**, also etwa 2× Kapazität:
  - Bei wenig Last laufen die Batches über das Zeitfenster.
  - Um die Kapazität herum werden die Batches voll.
  - In der Spitze greift die Admission Control.

**Trade-off:** Ein grösseres Fenster oder ein grösserer Batch bringt mehr Durchsatz pro Modellaufruf, aber auch mehr Wartezeit pro Kommentar. Bei wenig Last wartet jeder Kommentar ungefähr das volle Fenster ab. Bei hoher Last füllen sich die Batches schneller, als das Fenster abläuft.

---

## Die wichtigsten Metriken

**Pflicht-Metriken laut Aufgabenblatt:**

| Metrik | Typ | Was sie zeigt |
|---|---|---|
| `comments_classified_total` | Counter | Anzahl klassifizierter Kommentare. Mit `rate()` ergibt das den Durchsatz in Kommentaren pro Sekunde. |
| `batches_processed_total` | Counter | Anzahl Modellaufrufe. Im Verhältnis zu den Kommentaren zeigt sie, wie gut das Batching bündelt. |
| `batch_size` | Histogram (Buckets 1–8) | Effektive Batch-Grösse. Bei wenig Last liegt der Durchschnitt nahe 1, bei hoher Last nahe 8. |
| `batch_inference_duration_seconds` | Histogram | Reine Modellzeit pro Batch. Sie wächst mit der Batch-Grösse, aber weniger als linear: Das ist der Gewinn des Batchings. |
| `batch_wait_time_seconds` | Histogram | Zeit vom Eintreffen eines Kommentars bis zum Start seines Batches. Normal ist sie höchstens so lang wie das Zeitfenster. Wächst sie darüber hinaus, staut sich die Queue. |
| `microbatch_queue_size` | Gauge | Wartende Kommentare. Steigt sie dauerhaft, ist die Ankunftsrate grösser als die Verarbeitungsrate (Little's Law). |
| `comments_classified_by_label_total{label}` | Counter | Verteilung der Kategorien, also welche Art von Diskussion gerade entsteht. |

**Zusatz-Metriken:**

| Metrik | Typ | Was sie zeigt |
|---|---|---|
| `classify_request_duration_seconds` | Histogram | End-to-End-Latenz, die der Client spürt: Wartezeit plus Inference. |
| `batches_by_trigger_total{trigger}` | Counter | Ob Batches durch das Zeitfenster (`window`) oder durch die volle Batch-Grösse (`max_size`) ausgelöst werden. |
| `comments_rejected_total` | Counter | Durch Admission Control abgelehnte Kommentare (HTTP 429). |
| `batch_errors_total` | Counter | Fehlgeschlagene Batches. |

Die **Histogramm-Buckets sind selbst gesetzt**. Die Default-Buckets reichen nur bis 10 s und passen nicht zu Batch-Grössen. Damit würden p95-Werte falsch angezeigt.

## Grafana-Dashboard

Das Dashboard wird automatisch provisioniert und liegt als Export in [grafana/dashboards/kommentar_classifier.json](grafana/dashboards/kommentar_classifier.json).

| Panel | PromQL |
|---|---|
| Kommentare pro Sekunde | `rate(comments_classified_total[1m])` |
| Batches pro Minute | `rate(batches_processed_total[1m]) * 60` |
| Ø Batch-Grösse | `rate(batch_size_sum[1m]) / rate(batch_size_count[1m])` |
| p95 Inference-Latenz | `histogram_quantile(0.95, rate(batch_inference_duration_seconds_bucket[5m]))` |
| p95 Batch-Wartezeit | `histogram_quantile(0.95, rate(batch_wait_time_seconds_bucket[5m]))` |
| p95 End-to-End-Latenz | `histogram_quantile(0.95, rate(classify_request_duration_seconds_bucket[5m]))` |
| Queue-Grösse | `microbatch_queue_size` |
| Batch-Trigger | `sum by (trigger) (rate(batches_by_trigger_total[1m]) * 60)` |
| Kommentare nach Label | `sum by (label) (rate(comments_classified_by_label_total[5m]))` |
| Stat-Kacheln | Totale Kommentare, Batches, aktuelle Queue, Anzahl 429 |

**Screenshot während des Loadtests:**

![Grafana-Dashboard während des Loadtests](docs/grafana_dashboard.png)

Die Werte stammen aus dem Lauf vom 29.11.2026.

**Durchsatz und Fehler:**
- 494 Requests, davon 0 % Fehler.
- Durchsatz am Kapazitätslimit: ~1.6 Kommentare/s.

**Batching und Queue:**
- Bei wenig Last ist die Batch-Grösse ≈ 1, ausgelöst durch das Zeitfenster.
- In der Spitze sind die Batches voll (8), ausgelöst durch `max_size`.
- Die Queue erreicht das Limit 32 (rote Linie), und 92 Kommentare werden mit 429 abgelehnt.

Die hohen p95-Werte am linken Rand sind ein Rest eines vorherigen Überlast-Laufs im 5-Minuten-Fenster von `rate()`.

---

## Abgabe-Checkliste

| Bewertungspunkt | Wo |
|---|---|
| 1. NLP-Inference funktioniert | `POST /classify` → [main.py](classifier/app/main.py), [model.py](classifier/app/model.py) |
| 2. Sinnvolle Labels | Abschnitt *Kommentar-Labels*, [config.py](classifier/app/config.py) |
| 3. Microbatching (Fenster + max. Grösse) | [batcher.py](classifier/app/batcher.py), Abschnitt *Wie Microbatching umgesetzt wurde*, Tests |
| 4. Prometheus-Metriken unter `/metrics` | [metrics.py](classifier/app/metrics.py), Abschnitt *Die wichtigsten Metriken* |
| 5. Grafana-Dashboard | [grafana/dashboards/kommentar_classifier.json](grafana/dashboards/kommentar_classifier.json) |
| 6. docker-compose mit 3 Services | [docker-compose.yml](docker-compose.yml), [prometheus.yml](prometheus/prometheus.yml) |
| 7. Dokumentation (Starten, Testen, Metriken) | dieses README |
| 8. Screenshot | [docs/grafana_dashboard.png](docs/grafana_dashboard.png) |

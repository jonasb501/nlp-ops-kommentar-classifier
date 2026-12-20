#!/usr/bin/env bash
# Schnelltest nach "docker compose up": beide Batch-Trigger auslösen und Metriken zeigen.
set -euo pipefail
URL="${URL:-http://localhost:8080}"

echo "== Health"
curl -s "$URL/health"; echo

echo "== 1 Kommentar"
curl -s -X POST "$URL/classify" -H 'Content-Type: application/json' \
  -d '{"comment": "Ich habe den Artikel nicht gelesen, aber ich bin trotzdem dagegen."}'; echo

echo "== 3 Kommentare parallel  -> 1 Batch à 3 (Trigger: window)"
for c in "Gut recherchiert, danke!" "Weiss jemand, wann das Hallenbad öffnet?" "Wow, schon wieder eine Steuererhöhung. Genau was wir brauchten."; do
  curl -s -X POST "$URL/classify" -H 'Content-Type: application/json' -d "{\"comment\": \"$c\"}" &
done; wait; echo

echo "== 10 Kommentare parallel -> Batch à 8 (Trigger: max_size) + Batch à 2"
for i in $(seq 1 10); do
  curl -s -o /dev/null -X POST "$URL/classify" -H 'Content-Type: application/json' \
    -d "{\"comment\": \"Testkommentar Nummer $i zur Abstimmung.\"}" &
done; wait

echo "== Metriken"
curl -s "$URL/metrics/" | grep -E '^(comments_classified_total|batches_processed_total|batches_by_trigger_total|batch_size_(sum|count)|microbatch_queue_size|comments_classified_by_label_total)'

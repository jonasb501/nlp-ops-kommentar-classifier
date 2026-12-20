// Loadtest für POST /classify mit konstanter Ankunftsrate (Open Model).
// Warum Arrival Rate statt fixer VUs? VUs warten auf die Antwort und drosseln so die Last
// selbst -> Überlast wird unterschätzt (D1, F 94-95).
//
// Phasen: wenig Last (Batches über das Zeitfenster) -> mittlere Last -> Überlast
// (volle Batches über max_size, Queue wächst) -> Abklingen.
import http from 'k6/http';
import { check } from 'k6';
import { SharedArray } from 'k6/data';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8080';
// Kapazität auf CPU (8 Kerne): ca. 1.6 Kommentare/s bei vollen 8er-Batches.
const PEAK = Number(__ENV.PEAK_RATE || 3); // Spitze ≈ 2× Kapazität -> Queue füllt sich, 429 greift

const comments = new SharedArray('comments', () => JSON.parse(open('./comments.json')));

export const options = {
  scenarios: {
    comments: {
      executor: 'ramping-arrival-rate',
      startRate: 60,
      timeUnit: '1m',                         // Raten pro Minute (k6 braucht Ganzzahlen)
      preAllocatedVUs: 50,
      maxVUs: 300,
      stages: [
        { duration: '1m', target: 60 },                 // 1/s: Trigger meist "window" (Batches < 8)
        { duration: '1m', target: Math.round(PEAK * 30) },  // PEAK/2 ≈ Kapazität
        { duration: '2m', target: Math.round(PEAK * 60) },  // Spitze: Trigger "max_size", Queue wächst
        { duration: '1m', target: 0 },          // Queue baut sich ab
      ],
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.05'],          // 429 zählt nicht als Fehler (s. unten)
  },
};

// 429 = gewollte Admission Control, kein Fehler
http.setResponseCallback(http.expectedStatuses(200, 429));

export default function () {
  const comment = comments[Math.floor(Math.random() * comments.length)];
  const res = http.post(`${BASE_URL}/classify`, JSON.stringify({ comment }), {
    headers: { 'Content-Type': 'application/json' },
    timeout: '60s',
  });
  check(res, {
    'status 200 oder 429': (r) => r.status === 200 || r.status === 429,
    'hat label (bei 200)': (r) => r.status !== 200 || !!r.json('label'),
  });
}

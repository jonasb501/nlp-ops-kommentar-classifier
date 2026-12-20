"""Zero-Shot-Classification mit facebook/bart-large-mnli.

Zero-Shot via NLI: Für jeden Kommentar (Prämisse) und jede Label-Hypothese bewertet das
Modell, ob die Hypothese folgt ("entailment"). Ein Batch mit 8 Kommentaren und 6 Labels
bedeutet also 48 Prämisse/Hypothese-Paare – darum lohnt sich Batching.
"""
import logging

from app.config import HYPOTHESIS_TEMPLATE, LABELS, MODEL_ID, TORCH_NUM_THREADS

log = logging.getLogger(__name__)


class ZeroShotClassifier:
    def __init__(self) -> None:
        self._pipe = None
        self._hypotheses = list(LABELS.values())
        self._name_by_hypothesis = {hyp: name for name, hyp in LABELS.items()}

    @property
    def ready(self) -> bool:
        return self._pipe is not None

    def load(self) -> None:
        """Lädt das Modell (beim ersten Start ~1.6 GB Download in den HF-Cache)."""
        import torch
        from transformers import pipeline

        if TORCH_NUM_THREADS > 0:
            torch.set_num_threads(TORCH_NUM_THREADS)
        log.info("Lade %s …", MODEL_ID)
        self._pipe = pipeline("zero-shot-classification", model=MODEL_ID, device=-1)
        log.info("Modell bereit.")

    def classify_batch(self, comments: list[str]) -> list[tuple[str, float]]:
        """Klassifiziert alle Kommentare in EINEM Pipeline-Aufruf (blockierend, CPU-bound).

        Rückgabe pro Kommentar: (Anzeige-Label, Score des besten Labels).
        """
        if self._pipe is None:
            raise RuntimeError("Modell ist noch nicht geladen")
        outputs = self._pipe(
            comments,
            candidate_labels=self._hypotheses,
            hypothesis_template=HYPOTHESIS_TEMPLATE,
            multi_label=False,  # Scores über alle Labels summieren sich zu 1
            batch_size=len(comments) * len(self._hypotheses),  # alle Paare in einem Forward Pass
        )
        if isinstance(outputs, dict):  # Sicherheitsnetz: manche Versionen entpacken 1er-Listen
            outputs = [outputs]
        return [
            (self._name_by_hypothesis[out["labels"][0]], float(out["scores"][0]))
            for out in outputs
        ]


classifier = ZeroShotClassifier()

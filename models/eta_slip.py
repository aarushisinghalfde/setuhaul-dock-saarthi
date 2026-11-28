"""ETA-slip risk model (bonus ML, LLD §15): P(declared ETA slips by > 20 min).

Trained on synthetic history (generator.eta_history, seed 42) because the snapshot has 12 ETA rows. It only
nudges the planning buffer (HIGH -> MEDIUM confidence when risk >= 0.6); it never books, ranks or escalates.
Compared against a confidence-only baseline so the readout can show whether the model earns its place.

    python -m models.eta_slip --train      # writes models/eta_slip.pkl and results/eta_slip_eval.json
"""
from __future__ import annotations

import csv
import json
import pickle
from functools import lru_cache

from common.settings import ROOT, results_dir

DATA = ROOT / "data" / "synthetic" / "eta_history.csv"
MODEL_PATH = ROOT / "models" / "eta_slip.pkl"
NUM = ["distance_km", "hour", "monsoon"]
CAT = ["confidence", "carrier_id", "delay_reason"]
RISK_THRESHOLD = 0.6


def _rows():
    if not DATA.exists():
        import random

        from generator.generate import eta_history

        rows = eta_history(random.Random(42))
        DATA.parent.mkdir(parents=True, exist_ok=True)
        with open(DATA, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    with open(DATA, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _frame(rows):
    X = [{**{k: float(r[k]) for k in NUM}, "peak": float(int(float(r["hour"])) in (8, 9, 10, 17, 18, 19)),
          "night": float(int(float(r["hour"])) < 5), **{k: r[k] for k in CAT}} for r in rows]
    y = [int(r["slipped_20"]) for r in rows]
    return X, y


def train(seed: int = 42) -> dict:
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss, roc_auc_score
    from sklearn.model_selection import train_test_split
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    X, y = _frame(_rows())
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, random_state=seed, stratify=y)
    model = make_pipeline(DictVectorizer(sparse=False), StandardScaler(), LogisticRegression(max_iter=1000))
    model.fit(Xtr, ytr)
    p = model.predict_proba(Xte)[:, 1]
    base = make_pipeline(DictVectorizer(sparse=False), LogisticRegression(max_iter=1000))
    base.fit([{"confidence": r["confidence"]} for r in Xtr], ytr)
    pb = base.predict_proba([{"confidence": r["confidence"]} for r in Xte])[:, 1]
    flagged = [pi >= RISK_THRESHOLD for pi in p]
    tp = sum(1 for f, t in zip(flagged, yte, strict=True) if f and t)
    report = {
        "n_train": len(Xtr), "n_test": len(Xte), "slip_rate": round(sum(y) / len(y), 3),
        "auc_model": round(roc_auc_score(yte, p), 3), "auc_confidence_only": round(roc_auc_score(yte, pb), 3),
        "brier_model": round(brier_score_loss(yte, p), 4), "brier_confidence_only": round(brier_score_loss(yte, pb), 4),
        "threshold": RISK_THRESHOLD, "flag_rate": round(sum(flagged) / len(flagged), 3),
        "precision_at_threshold": round(tp / max(sum(flagged), 1), 3),
        "recall_at_threshold": round(tp / max(sum(yte), 1), 3),
        "data": "synthetic (seeded); not evidence about real SetuHaul drivers",
    }
    model.fit(X, y)
    with open(MODEL_PATH, "wb") as f:
        pickle.dump(model, f)
    out = results_dir() / "eta_slip_eval.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


@lru_cache(maxsize=1)
def _model():
    if not MODEL_PATH.exists():
        train()
    with open(MODEL_PATH, "rb") as f:
        return pickle.load(f)  # noqa: S301 - our own artefact


def risk(distance_km: float, hour: int, confidence: str, carrier_id: str, delay_reason: str | None,
         monsoon: int = 1) -> float:
    x = {"distance_km": float(distance_km), "hour": float(hour), "monsoon": float(monsoon),
         "peak": float(hour in (8, 9, 10, 17, 18, 19)), "night": float(hour < 5), "confidence": confidence,
         "carrier_id": carrier_id, "delay_reason": delay_reason or "NONE"}
    return float(_model().predict_proba([x])[0][1])


def adjust_confidence(confidence: str, p: float) -> str:
    """The only effect on planning: a HIGH-confidence ETA with high slip risk is planned as MEDIUM (+15 min)."""
    return "MEDIUM" if confidence == "HIGH" and p >= RISK_THRESHOLD else confidence


if __name__ == "__main__":
    print(json.dumps(train(), indent=2))

"""Our own language-ID model (mentor's suggestion): script check first, then a character n-gram classifier.

Labels: en, hi (Devanagari), hi-Latn (Hinglish, romanised Hindi), pa (Gurmukhi; romanised Punjabi maps to hi-Latn
replies, since drivers who type in Latin script read Hinglish). Training data: models/langid_corpus.py
(hand-written driver-style phrases + seeded augmentation). Model: TF-IDF char_wb 1-4 grams + logistic regression,
saved to models/langid.pkl by `python -m agent.langid --train`, evaluated on a held-out split.
"""
from __future__ import annotations

import pickle
import re
import unicodedata
from functools import lru_cache

from common.settings import ROOT, results_dir

MODEL_PATH = ROOT / "models" / "langid.pkl"
LANGS = ("en", "hi", "hi-Latn", "pa")
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_GURMUKHI = re.compile(r"[਀-੿]")
_LATIN = re.compile(r"[A-Za-z]")


def script_of(text: str) -> str | None:
    t = unicodedata.normalize("NFC", text or "")
    dev, gur, lat = len(_DEVANAGARI.findall(t)), len(_GURMUKHI.findall(t)), len(_LATIN.findall(t))
    if gur and gur >= dev:
        return "pa"
    if dev:
        return "hi"
    if lat:
        return "latin"
    return None


def train(seed: int = 42) -> dict:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, classification_report
    from sklearn.model_selection import GroupShuffleSplit
    from sklearn.pipeline import make_pipeline

    from models.langid_corpus import corpus

    X, y, groups = corpus(seed, groups=True)

    def make():
        return make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(1, 4), lowercase=True, min_df=1),
                             LogisticRegression(max_iter=2000, C=4.0))

    # Held-out TEMPLATES (not just held-out rows): augmented copies of a phrase never sit on both sides.
    accs, latin_accs = [], []
    for tr, te in GroupShuffleSplit(n_splits=5, test_size=0.25, random_state=seed).split(X, y, groups):
        pipe = make().fit([X[i] for i in tr], [y[i] for i in tr])
        pred = pipe.predict([X[i] for i in te])
        truth = [y[i] for i in te]
        accs.append(accuracy_score(truth, pred))
        lat = [(p, t) for p, t in zip(pred, truth, strict=True) if t in ("en", "hi-Latn")]
        latin_accs.append(sum(p == t for p, t in lat) / max(len(lat), 1))
    report = {"heldout_template_accuracy_mean": round(sum(accs) / len(accs), 4),
              "heldout_template_accuracy_min": round(min(accs), 4),
              "latin_en_vs_hinglish_accuracy_mean": round(sum(latin_accs) / len(latin_accs), 4),
              "n": len(X), "splits": len(accs),
              "per_class_last_split": classification_report(truth, pred, output_dict=True, zero_division=0)}
    pipe = make().fit(X, y)  # final model on all data
    import json

    out = results_dir() / "langid_eval.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({k: v for k, v in report.items() if not k.startswith("per_class")}, indent=2), encoding="utf-8")
    MODEL_PATH.parent.mkdir(exist_ok=True)
    with open(MODEL_PATH, "wb") as f:
        pickle.dump(pipe, f)
    return report


@lru_cache(maxsize=1)
def _model():
    if not MODEL_PATH.exists():
        train()
    with open(MODEL_PATH, "rb") as f:
        return pickle.load(f)  # noqa: S301 - our own artefact, built by train()


def detect(text: str, fallback: str = "en") -> tuple[str, float, str]:
    """Returns (lang, confidence, method). Script rule wins for Devanagari/Gurmukhi; the model decides Latin text."""
    sc = script_of(text)
    if sc in ("hi", "pa"):
        return sc, 0.99, "script"
    if sc is None:
        return fallback, 0.0, "fallback"
    m = _model()
    probs = m.predict_proba([text])[0]
    classes = list(m.classes_)
    latin = {c: p for c, p in zip(classes, probs, strict=True) if c in ("en", "hi-Latn")}
    lang = str(max(latin, key=latin.get))
    conf = float(latin[lang] / max(sum(latin.values()), 1e-9))
    if len(text.split()) <= 2 and conf < 0.95:  # "ok", "11:20" -> keep the profile language
        return fallback, round(conf, 3), "short-text-fallback"
    return lang, round(conf, 3), "model"


if __name__ == "__main__":
    import json
    import sys

    if "--train" in sys.argv:
        print(json.dumps({k: v for k, v in train().items() if not k.startswith("per_class")}, indent=2))
    else:
        print(detect(" ".join(sys.argv[1:])))

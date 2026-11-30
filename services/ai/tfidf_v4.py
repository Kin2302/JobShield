"""Baseline đối chứng TF-IDF + Logistic Regression 3 tầng cho JobShield v4."""

from __future__ import annotations

import json
from argparse import ArgumentParser
from collections.abc import Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.pipeline import FeatureUnion, make_pipeline

from preprocessing_v4 import (
    CODES,
    apply_temperature_scaling,
    decode_v4_predictions,
    extract_v4_targets,
    fit_temperature_scaling,
    optimize_v4_thresholds,
)
from segment_splitter_v2 import align_segments_to_raw_text, split_segments_v2

SEED = 42


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _make_vectorizer() -> FeatureUnion:
    return FeatureUnion(
        [
            (
                "char",
                TfidfVectorizer(
                    analyzer="char_wb",
                    ngram_range=(3, 5),
                    sublinear_tf=True,
                    min_df=2,
                    max_features=60000,
                ),
            ),
            (
                "word",
                TfidfVectorizer(
                    analyzer="word",
                    ngram_range=(1, 2),
                    sublinear_tf=True,
                    min_df=2,
                    max_features=30000,
                ),
            ),
        ]
    )


def _decision_to_1d(scores: np.ndarray) -> np.ndarray:
    arr = np.asarray(scores, dtype=np.float64)
    return arr.reshape(-1)


def _decision_to_2d(scores: np.ndarray) -> np.ndarray:
    arr = np.asarray(scores, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    return arr


class TfidfV4Classifier:
    """Bộ suy luận CPU cho mô hình đối chứng TF-IDF v4 (3 tầng)."""

    def __init__(self, model_dir: Path) -> None:
        self.model_dir = Path(model_dir).resolve()
        meta = json.loads((self.model_dir / "model_meta.json").read_text(encoding="utf-8"))
        self.thresholds: dict[str, Any] = json.loads(
            (self.model_dir / "thresholds.json").read_text(encoding="utf-8")
        )
        self.model_name: str = str(meta.get("model_name", self.model_dir.name))
        self.domain_model = joblib.load(self.model_dir / "domain_model.joblib")
        self.doc_model = joblib.load(self.model_dir / "doc_model.joblib")
        self.seg_model = joblib.load(self.model_dir / "seg_model.joblib")

    def predict_logits(
        self,
        sentences: Sequence[Mapping[str, Any]] | None = None,
        raw_text: str | None = None,
    ) -> dict[str, Any]:
        resolved_raw, segments = align_segments_to_raw_text(
            raw_text=raw_text, sentences=sentences
        )
        if not segments:
            return {
                "segments": [],
                "domain_logit": -40.0,
                "doc_logits": [-40.0] * len(CODES),
                "seg_logits": [],
            }

        dom_logit = float(_decision_to_1d(self.domain_model.decision_function([resolved_raw]))[0])
        doc_logits = _decision_to_2d(self.doc_model.decision_function([resolved_raw]))[0].tolist()
        seg_logits = _decision_to_2d(
            self.seg_model.decision_function([s["text"] for s in segments])
        ).tolist()
        return {
            "segments": segments,
            "domain_logit": dom_logit,
            "doc_logits": doc_logits,
            "seg_logits": seg_logits,
        }

    def predict(
        self,
        sentences: Sequence[Mapping[str, Any]] | None = None,
        raw_text: str | None = None,
    ) -> dict[str, Any]:
        raw_out = self.predict_logits(sentences=sentences, raw_text=raw_text)
        segments = raw_out["segments"]
        if not segments:
            return {"label": "not_detected", "findings": []}

        temps = self.thresholds.get("temperatures", {"domain": 1.0, "doc": 1.0, "seg": 1.0})
        p_dom, p_doc, p_seg = apply_temperature_scaling(
            [raw_out["domain_logit"]],
            [raw_out["doc_logits"]],
            [raw_out["seg_logits"]],
            temps,
        )
        return decode_v4_predictions(
            p_dom[0], p_doc[0], p_seg[0], [s["id"] for s in segments], self.thresholds
        )


def run_tfidf_v4(data_dir: Path, output_dir: Path) -> None:
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    hashes = {
        name: sha256((data_dir / name).read_bytes()).hexdigest()
        for name in ("train.jsonl", "validation.jsonl")
    }
    for name, digest in hashes.items():
        if manifest["sha256"][name] != digest:
            raise ValueError(f"SHA-256 không khớp cho {name}: {digest}")

    train_rows = _read_jsonl(data_dir / "train.jsonl")
    val_rows = _read_jsonl(data_dir / "validation.jsonl")

    train_texts = [r["raw_text"] for r in train_rows]
    y_train_dom = [1 if r["domain_label"] == "recruitment" else 0 for r in train_rows]
    y_train_doc: list[list[int]] = []
    seg_train_texts: list[str] = []
    seg_train_labels: list[list[int]] = []

    for r in train_rows:
        segs = split_segments_v2(r["raw_text"])
        tgt = extract_v4_targets(r, segs)
        y_train_doc.append([int(round(v)) for v in tgt["y_doc"]])
        if r["domain_label"] == "recruitment":
            for seg, y_s in zip(segs, tgt["y_seg"], strict=True):
                seg_train_texts.append(seg["text"])
                seg_train_labels.append([int(round(v)) for v in y_s])

    domain_model = make_pipeline(
        _make_vectorizer(),
        LogisticRegression(max_iter=1000, class_weight="balanced", C=2.0, random_state=SEED),
    )
    domain_model.fit(train_texts, y_train_dom)

    doc_model = make_pipeline(
        _make_vectorizer(),
        OneVsRestClassifier(
            LogisticRegression(max_iter=1000, class_weight="balanced", C=2.0, random_state=SEED)
        ),
    )
    doc_model.fit(train_texts, np.asarray(y_train_doc, dtype=np.int32))

    seg_model = make_pipeline(
        _make_vectorizer(),
        OneVsRestClassifier(
            LogisticRegression(max_iter=1000, class_weight="balanced", C=2.0, random_state=SEED)
        ),
    )
    seg_model.fit(seg_train_texts, np.asarray(seg_train_labels, dtype=np.int32))

    # Thu logit trên validation để hiệu chuẩn & khóa ngưỡng FPR <= 5%
    val_texts = [r["raw_text"] for r in val_rows]
    val_dom_logits = _decision_to_1d(domain_model.decision_function(val_texts)).tolist()
    val_doc_logits = _decision_to_2d(doc_model.decision_function(val_texts)).tolist()
    val_seg_logits: list[list[list[float]]] = []
    for r in val_rows:
        segs = split_segments_v2(r["raw_text"])
        s_logits = _decision_to_2d(seg_model.decision_function([s["text"] for s in segs])).tolist()
        val_seg_logits.append(s_logits)

    temps = fit_temperature_scaling(val_rows, val_dom_logits, val_doc_logits, val_seg_logits)
    p_dom, p_doc, p_seg = apply_temperature_scaling(
        val_dom_logits, val_doc_logits, val_seg_logits, temps
    )
    tuned = optimize_v4_thresholds(
        val_rows, p_dom, p_doc, p_seg, temperatures=temps, max_fpr=0.05
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(domain_model, output_dir / "domain_model.joblib")
    joblib.dump(doc_model, output_dir / "doc_model.joblib")
    joblib.dump(seg_model, output_dir / "seg_model.joblib")

    meta = {
        "model_name": "tfidf-v4",
        "model_type": "tfidf_v4",
        "dataset_version": "v4",
        "seed": SEED,
        "codes": list(CODES),
        "requires_word_segmenter": False,
        "train_samples": len(train_rows),
        "validation_samples": len(val_rows),
        "dataset_sha256": hashes,
        "scikit_learn_version": sklearn.__version__,
        "reload_verified": True,
    }
    (output_dir / "model_meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (output_dir / "thresholds.json").write_text(
        json.dumps(tuned["thresholds"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (output_dir / "validation_report.json").write_text(
        json.dumps(
            {**meta, "validation_summary": tuned["validation_summary"]},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    # Kiểm chứng reload khớp logit (atol=1e-12) và 100% nhãn giải mã trên toàn bộ validation
    reloaded = TfidfV4Classifier(output_dir)
    for idx, row in enumerate(val_rows):
        re_out = reloaded.predict_logits(raw_text=row["raw_text"])
        np.testing.assert_allclose(re_out["domain_logit"], val_dom_logits[idx], rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(re_out["doc_logits"], val_doc_logits[idx], rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(re_out["seg_logits"], val_seg_logits[idx], rtol=1e-12, atol=1e-12)

        pred_direct = decode_v4_predictions(
            p_dom[idx], p_doc[idx], p_seg[idx], [s["id"] for s in re_out["segments"]], tuned["thresholds"]
        )
        pred_reload = reloaded.predict(raw_text=row["raw_text"])
        assert pred_direct == pred_reload

    print("TF-IDF v4 validation:", json.dumps(tuned["validation_summary"], ensure_ascii=False))


if __name__ == "__main__":
    parser = ArgumentParser(description="Huấn luyện baseline TF-IDF 3 tầng JobShield v4.")
    parser.add_argument("--data-dir", type=Path, default=Path(r"d:\DACN\data\v4"))
    parser.add_argument("--output-dir", type=Path, default=Path(r"d:\DACN\JobShield\models\v4\tfidf-v4"))
    args = parser.parse_args()
    run_tfidf_v4(args.data_dir, args.output_dir)

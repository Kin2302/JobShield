"""Chấm đối đầu 5 mô hình JobShield (v3 vs v4) trên PQ-v2, test-v3-64 và benchmark CPU/RAM."""

from __future__ import annotations

import contextlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
import psutil

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[2]
WORKSPACE_ROOT = REPO_ROOT.parent
AI_DIR = REPO_ROOT / "services" / "ai"
LEGACY_AI_DIR = REPO_ROOT / "tests" / "evaluation" / "_legacy_ai"
DATA_V4_DIR = WORKSPACE_ROOT / "data" / "v4"
DATA_V3_DIR = WORKSPACE_ROOT / "data" / "v3"
MODELS_V3_DIR = REPO_ROOT / "models" / "v3"
MODELS_V4_DIR = REPO_ROOT / "models" / "v4"
VNCORENLP_DIR = REPO_ROOT / "models" / "vncorenlp"
DEFAULT_JDK_DIR = Path("C:/Program Files/Microsoft/jdk-21.0.13.21-hotspot")

if not os.environ.get("JAVA_HOME") and DEFAULT_JDK_DIR.exists():
    os.environ["JAVA_HOME"] = str(DEFAULT_JDK_DIR)

for p in (AI_DIR, LEGACY_AI_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from preprocessing_v3 import CODES as V3_CODES, normalize_sentences  # noqa: E402
from preprocessing_v4 import (  # noqa: E402
    CODES,
    apply_temperature_scaling,
    extract_v4_targets,
)
from segment_splitter_v2 import SegmentV2, split_segments_v2  # noqa: E402

MODEL_SPECS: dict[str, dict[str, Any]] = {
    "phobert-v3-typeA": {
        "kind": "v3",
        "dir": MODELS_V3_DIR / "jobshield-phobert-v3-typeA",
        "label": "PhoBERT v3 TypeA (v0.9)",
    },
    "tfidf-v4": {
        "kind": "tfidf_v4",
        "dir": MODELS_V4_DIR / "tfidf-v4",
        "label": "TF-IDF v4 (3 tầng)",
    },
    "jobshield-phobert-v4": {
        "kind": "neural_v4",
        "dir": MODELS_V4_DIR / "jobshield-phobert-v4",
        "label": "PhoBERT v4 (256 + VnCoreNLP)",
    },
    "jobshield-xlmr-v4": {
        "kind": "neural_v4",
        "dir": MODELS_V4_DIR / "jobshield-xlmr-v4",
        "label": "XLM-RoBERTa v4 (512)",
    },
    "jobshield-mdeberta-v4": {
        "kind": "neural_v4",
        "dir": MODELS_V4_DIR / "jobshield-mdeberta-v4",
        "label": "mDeBERTa-v3 v4 (512)",
    },
}

EXPECTED_VAL_PARITY: dict[str, tuple[int, int, int, int, float, int]] = {
    "jobshield-phobert-v4": (0, 0, 39, 2, 0.8738, 131),
    "jobshield-xlmr-v4": (0, 2, 40, 1, 0.7719, 125),
    "tfidf-v4": (0, 0, 35, 6, 0.8119, 127),
    "jobshield-mdeberta-v4": (1, 0, 33, 8, 0.7826, 125),
}

# --- Bộ tách câu v0.9 (khớp LocalSentenceSplitter.cs v0.9 + tọa độ Python code-point) ---
_V3_SPEAKER_PREFIXES: tuple[tuple[str, str], ...] = (
    ("bên tuyển dụng:", "recruiter"),
    ("nhà tuyển dụng:", "recruiter"),
    ("tuyển dụng:", "recruiter"),
    ("quản lý:", "recruiter"),
    ("admin:", "recruiter"),
    ("ntd:", "recruiter"),
    ("hr:", "recruiter"),
    ("ứng viên:", "applicant"),
    ("uv:", "applicant"),
)
_V3_ABBREVIATIONS: frozenset[str] = frozenset(
    {"tp", "sđt", "sdt", "p", "q", "tx", "tt", "tnhh", "cp", "mr", "ms", "mrs", "dr", "th", "ts", "ths"}
)


def _v3_detect_turn_metadata(line: str) -> tuple[str, str]:
    low = line.lower()
    for prefix, speaker in _V3_SPEAKER_PREFIXES:
        if low.startswith(prefix):
            return ("message", speaker)
    return ("unknown", "unknown")


def _v3_is_abbr_before(line: str, dot_index: int) -> bool:
    idx = dot_index - 1
    while idx >= 0 and (line[idx].isalnum() or line[idx] == "_"):
        idx -= 1
    token = line[idx + 1 : dot_index].lower()
    return len(token) > 0 and token in _V3_ABBREVIATIONS


def _v3_split_line(line: str) -> list[str]:
    out: list[str] = []
    start = 0
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch in ".!?":
            punct_end = i + 1
            while punct_end < n and line[punct_end] in ".!?":
                punct_end += 1
            if (
                punct_end < n
                and line[punct_end].isspace()
                and not (ch == "." and punct_end == i + 1 and _v3_is_abbr_before(line, i))
            ):
                seg = line[start:punct_end].strip()
                if seg:
                    out.append(seg)
                start = punct_end
                while start < n and line[start].isspace():
                    start += 1
                i = start
                continue
            i = punct_end
            continue
        i += 1
    if start < n:
        tail = line[start:].strip()
        if tail:
            out.append(tail)
    return out


def split_segments_v3_with_offsets(raw_text: str) -> tuple[list[dict[str, Any]], list[SegmentV2]]:
    """Tái lập LocalSentenceSplitter v0.9, trả kèm SegmentV2 với tọa độ code-point Python."""
    if not raw_text or not raw_text.strip():
        return [], []
    raw_sentences: list[tuple[str, str, str, int]] = []
    for line_idx, raw_line in enumerate(raw_text.replace("\r\n", "\n").split("\n")):
        trimmed = raw_line.strip()
        if not trimmed:
            continue
        s_type, speaker = _v3_detect_turn_metadata(trimmed)
        for sent in _v3_split_line(trimmed):
            raw_sentences.append((sent, s_type, speaker, line_idx))

    ai_input: list[dict[str, Any]] = []
    segments: list[SegmentV2] = []
    pos = 0
    n = len(raw_text)
    for idx, (s_text, s_type, speaker, line_idx) in enumerate(raw_sentences, 1):
        s_trimmed = s_text.strip()
        while pos < n and raw_text[pos].isspace():
            pos += 1
        if not raw_text.startswith(s_trimmed, pos):
            raise ValueError(f"Offset mismatch v0.9 at pos={pos} for {s_trimmed!r}")
        start = pos
        end = pos + len(s_trimmed)
        pos = end
        sid = f"c{idx}"
        ai_input.append({"id": sid, "type": s_type, "speaker": speaker, "text": s_trimmed})
        segments.append(
            {
                "id": sid,
                "text": s_trimmed,
                "start": start,
                "end": end,
                "utf16_start": start,
                "utf16_end": end,
                "line_index": line_idx,
            }
        )
    if raw_text[pos:].strip():
        raise ValueError("Trailing non-whitespace after v0.9 SentencePreparation")
    return ai_input, segments


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _file_sha256(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def verify_integrity() -> dict[str, Any]:
    """Kiểm tra cứng SHA-256 của Dataset v4, Dataset v3 và 3 gói zip mô hình v4."""
    v4_manifest = json.loads((DATA_V4_DIR / "manifest.json").read_text(encoding="utf-8"))
    v4_hashes: dict[str, str] = {}
    for name in ("train.jsonl", "validation.jsonl", "test.jsonl", "provenance.jsonl"):
        digest = _file_sha256(DATA_V4_DIR / name)
        if v4_manifest["sha256"][name] != digest:
            raise ValueError(f"SHA-256 v4 không khớp cho {name}: {digest}")
        v4_hashes[name] = digest

    v3_manifest = json.loads((DATA_V3_DIR / "manifest.json").read_text(encoding="utf-8"))
    v3_hashes: dict[str, str] = {}
    for name in ("validation.jsonl", "test.jsonl", "provenance.jsonl"):
        digest = _file_sha256(DATA_V3_DIR / name)
        if v3_manifest["sha256"][name] != digest:
            raise ValueError(f"SHA-256 v3 không khớp cho {name}: {digest}")
        v3_hashes[name] = digest

    archives_dir = MODELS_V4_DIR / "archives"
    zip_hashes: dict[str, str] = {}
    for line in (archives_dir / "sha256sums.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        expected_hash, filename = line.split(None, 1)
        filename = filename.strip()
        actual_hash = _file_sha256(archives_dir / filename)
        if expected_hash != actual_hash:
            raise ValueError(f"SHA-256 archive không khớp cho {filename}: {actual_hash}")
        zip_hashes[filename] = actual_hash

    return {"v4": v4_hashes, "v3": v3_hashes, "archives": zip_hashes}


def _f1(tp: int, fp: int, fn: int) -> float:
    denom = 2 * tp + fp + fn
    return round((2.0 * tp / denom) if denom > 0 else 0.0, 4)


def _length_bin(raw_text: str) -> str:
    n_segs = len(split_segments_v2(raw_text))
    if n_segs <= 3:
        return "short"
    if n_segs <= 7:
        return "medium"
    return "long"


def _latency_stats(ms_list: list[float]) -> dict[str, Any]:
    if not ms_list:
        return {"n": 0, "mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    arr = np.asarray(ms_list, dtype=np.float64)
    return {
        "n": len(ms_list),
        "mean_ms": round(float(np.mean(arr)), 2),
        "p50_ms": round(float(np.percentile(arr, 50)), 2),
        "p95_ms": round(float(np.percentile(arr, 95)), 2),
        "max_ms": round(float(np.max(arr)), 2),
    }


def _validate_prediction_invariants(pred: dict[str, Any], valid_seg_ids: set[str]) -> bool:
    label = pred.get("label")
    findings = pred.get("findings")
    if label not in {"suspicious", "not_detected"} or not isinstance(findings, list):
        return False
    if label == "not_detected":
        return len(findings) == 0
    if not findings:
        return False
    for f in findings:
        ev_ids = f.get("evidence_sentence_ids")
        if f.get("code") not in CODES or not isinstance(ev_ids, list) or not ev_ids:
            return False
        if any(sid not in valid_seg_ids for sid in ev_ids):
            return False
    return True


def _score_v4_validation(
    rows: list[dict[str, Any]],
    preds_by_id: dict[str, dict[str, Any]],
    segs_by_id: dict[str, list[SegmentV2]],
) -> dict[str, Any]:
    fp_tc1 = 0
    fp_tc2 = 0
    tp = 0
    fn = 0
    span_tp = 0
    span_fp = 0
    span_fn = 0
    exact_match = 0

    for r in rows:
        sid = r["sample_id"]
        segs = segs_by_id[sid]
        tgt = extract_v4_targets(r, segs)
        gold_pairs = {
            (CODES[k], segs[i]["id"])
            for i in range(len(segs))
            for k in range(len(CODES))
            if tgt["y_seg"][i][k] > 0.5
        }
        pred = preds_by_id[sid]
        pred_pos = pred["label"] == "suspicious"
        pred_pairs = {
            (f["code"], seg_id)
            for f in pred["findings"]
            for seg_id in f["evidence_sentence_ids"]
        }
        is_pos = r["overall_label"] == "suspicious"

        if r["domain_label"] == "ood":
            if pred_pos:
                fp_tc1 += 1
        elif is_pos:
            if pred_pos:
                tp += 1
            else:
                fn += 1
        else:
            if pred_pos:
                fp_tc2 += 1

        if pred_pos == is_pos and pred_pairs == gold_pairs:
            exact_match += 1

        span_tp += len(pred_pairs & gold_pairs)
        span_fp += len(pred_pairs - gold_pairs)
        span_fn += len(gold_pairs - pred_pairs)

    return {
        "fp_tc1": fp_tc1,
        "fp_tc2": fp_tc2,
        "tp": tp,
        "fn": fn,
        "span_f1": _f1(span_tp, span_fp, span_fn),
        "exact_match": exact_match,
        "n": len(rows),
    }


def _score_pq_v2(
    rows: list[dict[str, Any]],
    preds_by_id: dict[str, dict[str, Any]],
    segs_by_id: dict[str, list[SegmentV2]],
    ood_pass_l1: int | None,
) -> dict[str, Any]:
    n_ood = 0
    n_tc2 = 0
    n_pos = 0
    fp_tc1 = 0
    fp_tc2 = 0
    tp = 0
    fn = 0
    tn = 0
    span_tp = 0
    span_fp = 0
    span_fn = 0
    exact_match = 0

    total_inter_chars = 0
    total_exp_chars = 0
    total_pred_chars = 0
    split_cut_inside = 0
    exact_code_set_match = 0
    core_code_covered = 0
    spurious_code_cases = 0

    by_channel: dict[str, list[bool]] = defaultdict(list)
    by_origin: dict[str, list[bool]] = defaultdict(list)
    by_len_pos: dict[str, list[bool]] = defaultdict(list)

    gold_doc_codes: dict[str, set[str]] = defaultdict(set)
    pred_doc_codes: dict[str, set[str]] = defaultdict(set)
    gold_seg_pairs: set[tuple[str, str, str]] = set()
    pred_seg_pairs: set[tuple[str, str, str]] = set()
    error_cases: dict[str, list[dict[str, Any]]] = {"fp_tc1": [], "fp_tc2": [], "fn": []}

    for r in rows:
        sid = r["sample_id"]
        raw_text = r["raw_text"]
        segs = segs_by_id[sid]
        seg_by_id = {s["id"]: s for s in segs}
        tgt = extract_v4_targets(r, segs)
        gold_pairs = {
            (CODES[k], segs[i]["id"])
            for i in range(len(segs))
            for k in range(len(CODES))
            if tgt["y_seg"][i][k] > 0.5
        }
        pred = preds_by_id[sid]
        pred_pos = pred["label"] == "suspicious"
        pred_pairs = {
            (f["code"], seg_id)
            for f in pred["findings"]
            for seg_id in f["evidence_sentence_ids"]
        }
        is_pos = r["overall_label"] == "suspicious"

        for code, seg_id in gold_pairs:
            gold_doc_codes[code].add(sid)
            gold_seg_pairs.add((sid, code, seg_id))
        for code, seg_id in pred_pairs:
            pred_doc_codes[code].add(sid)
            pred_seg_pairs.add((sid, code, seg_id))

        exp_codes = sorted({sp["code"] for sp in r.get("evidence_spans", [])})
        pred_codes = sorted({f["code"] for f in pred["findings"]})

        if r["domain_label"] == "ood":
            n_ood += 1
            if pred_pos:
                fp_tc1 += 1
                error_cases["fp_tc1"].append(
                    {
                        "sample_id": sid,
                        "channel": r["channel"],
                        "origin": r["origin"],
                        "predicted_codes": pred_codes,
                        "preview": raw_text[:140],
                    }
                )
            else:
                tn += 1
        elif is_pos:
            n_pos += 1
            by_channel[r["channel"]].append(pred_pos)
            by_origin[r["origin"]].append(pred_pos)
            by_len_pos[_length_bin(raw_text)].append(pred_pos)

            if pred_pos:
                tp += 1
            else:
                fn += 1
                error_cases["fn"].append(
                    {
                        "sample_id": sid,
                        "channel": r["channel"],
                        "origin": r["origin"],
                        "expected_codes": exp_codes,
                        "preview": raw_text[:140],
                    }
                )

            exp_chars: set[int] = set()
            for sp in r["evidence_spans"]:
                assert raw_text[sp["start"] : sp["end"]] == sp["text"], (
                    f"Gold span mismatch on {sid}"
                )
                exp_chars.update(range(sp["start"], sp["end"]))
                if any(sp["start"] < s["end"] < sp["end"] for s in segs):
                    split_cut_inside += 1

            pred_ev_ids = {seg_id for f in pred["findings"] for seg_id in f["evidence_sentence_ids"]}
            pred_chars: set[int] = set()
            for ev_id in pred_ev_ids:
                seg_obj = seg_by_id[ev_id]
                pred_chars.update(range(seg_obj["start"], seg_obj["end"]))

            total_inter_chars += len(exp_chars & pred_chars)
            total_exp_chars += len(exp_chars)
            total_pred_chars += len(pred_chars)

            if pred_codes == exp_codes:
                exact_code_set_match += 1
            if set(pred_codes) & set(exp_codes):
                core_code_covered += 1
            if set(pred_codes) - set(exp_codes):
                spurious_code_cases += 1
        else:
            n_tc2 += 1
            if pred_pos:
                fp_tc2 += 1
                error_cases["fp_tc2"].append(
                    {
                        "sample_id": sid,
                        "channel": r["channel"],
                        "origin": r["origin"],
                        "predicted_codes": pred_codes,
                        "preview": raw_text[:140],
                    }
                )
            else:
                tn += 1

        if pred_pos == is_pos and pred_pairs == gold_pairs:
            exact_match += 1

        span_tp += len(pred_pairs & gold_pairs)
        span_fp += len(pred_pairs - gold_pairs)
        span_fn += len(gold_pairs - pred_pairs)

    fp_total = fp_tc1 + fp_tc2
    per_code: dict[str, Any] = {}
    for code in CODES:
        g_docs = gold_doc_codes[code]
        p_docs = pred_doc_codes[code]
        doc_tp = len(g_docs & p_docs)
        doc_fp = len(p_docs - g_docs)
        doc_fn = len(g_docs - p_docs)
        g_sp = {x for x in gold_seg_pairs if x[1] == code}
        p_sp = {x for x in pred_seg_pairs if x[1] == code}
        per_code[code] = {
            "support_docs": len(g_docs),
            "pred_docs": len(p_docs),
            "doc_tp": doc_tp,
            "doc_fp": doc_fp,
            "doc_fn": doc_fn,
            "doc_precision": round(doc_tp / max(1, doc_tp + doc_fp), 4),
            "doc_recall": round(doc_tp / max(1, doc_tp + doc_fn), 4),
            "doc_f1": _f1(doc_tp, doc_fp, doc_fn),
            "seg_pair_f1": _f1(len(g_sp & p_sp), len(p_sp - g_sp), len(g_sp - p_sp)),
        }

    return {
        "n_total": len(rows),
        "n_ood": n_ood,
        "n_tc2": n_tc2,
        "n_pos": n_pos,
        "tc1": {
            "fp_tc1": fp_tc1,
            "fpr_tc1": round(fp_tc1 / max(1, n_ood), 4),
            "ood_pass_l1": ood_pass_l1,
        },
        "tc2": {
            "fp_tc2": fp_tc2,
            "fpr_tc2": round(fp_tc2 / max(1, n_tc2), 4),
        },
        "overall": {
            "tp": tp,
            "fp": fp_total,
            "fn": fn,
            "tn": tn,
            "precision": round(tp / max(1, tp + fp_total), 4),
            "recall": round(tp / max(1, tp + fn), 4),
            "f1": _f1(tp, fp_total, fn),
            "accuracy": round((tp + tn) / max(1, len(rows)), 4),
            "misses": fn,
            "false_alarms": fp_total,
        },
        "recall_breakdown": {
            "by_channel": {
                k: {"total": len(v), "tp": sum(v), "recall": round(sum(v) / max(1, len(v)), 4)}
                for k, v in sorted(by_channel.items())
            },
            "by_origin": {
                k: {"total": len(v), "tp": sum(v), "recall": round(sum(v) / max(1, len(v)), 4)}
                for k, v in sorted(by_origin.items())
            },
            "by_length": {
                k: {"total": len(v), "tp": sum(v), "recall": round(sum(v) / max(1, len(v)), 4)}
                for k, v in sorted(by_len_pos.items())
            },
        },
        "tc4": {
            "segment_span_precision": round(span_tp / max(1, span_tp + span_fp), 4),
            "segment_span_recall": round(span_tp / max(1, span_tp + span_fn), 4),
            "segment_span_f1": _f1(span_tp, span_fp, span_fn),
            "exact_match": exact_match,
            "exact_match_rate": round(exact_match / max(1, len(rows)), 4),
            "char_micro_precision": round(total_inter_chars / max(1, total_pred_chars), 4)
            if total_pred_chars
            else 0.0,
            "char_micro_recall": round(total_inter_chars / max(1, total_exp_chars), 4)
            if total_exp_chars
            else 0.0,
            "char_micro_f1": round(
                (2.0 * total_inter_chars / (total_exp_chars + total_pred_chars)), 4
            )
            if (total_exp_chars + total_pred_chars) > 0
            else 0.0,
            "clean_spillover_rate": round(
                (total_pred_chars - total_inter_chars) / max(1, total_pred_chars), 4
            )
            if total_pred_chars
            else 0.0,
            "split_cut_inside_span": split_cut_inside,
            "exact_code_set_match": exact_code_set_match,
            "exact_code_set_rate": round(exact_code_set_match / max(1, n_pos), 4),
            "core_code_covered": core_code_covered,
            "core_code_covered_rate": round(core_code_covered / max(1, n_pos), 4),
            "spurious_code_cases": spurious_code_cases,
            "spurious_code_rate": round(spurious_code_cases / max(1, n_pos), 4),
        },
        "per_code": per_code,
        "error_cases": error_cases,
    }


def _score_v3_slice(rows: list[dict[str, Any]], preds: dict[str, dict[str, Any]]) -> dict[str, Any]:
    truth_pos = {r["sample_id"] for r in rows if r["overall_label"] == "suspicious"}
    pred_pos = {r["sample_id"] for r in rows if preds[r["sample_id"]]["label"] == "suspicious"}
    tp = len(truth_pos & pred_pos)
    fp = len(pred_pos - truth_pos)
    fn = len(truth_pos - pred_pos)
    tn = len(rows) - tp - fp - fn

    gold_pairs = {
        (r["sample_id"], f["code"], sid)
        for r in rows
        for f in r["output"]["findings"]
        for sid in f["evidence_sentence_ids"]
    }
    pred_pairs = {
        (r["sample_id"], f["code"], sid)
        for r in rows
        for f in preds[r["sample_id"]]["findings"]
        for sid in f["evidence_sentence_ids"]
    }
    exact = 0
    for r in rows:
        sid = r["sample_id"]
        g = {(f["code"], x) for f in r["output"]["findings"] for x in f["evidence_sentence_ids"]}
        p = {(f["code"], x) for f in preds[sid]["findings"] for x in f["evidence_sentence_ids"]}
        if preds[sid]["label"] == r["overall_label"] and g == p:
            exact += 1

    per_code: dict[str, dict[str, Any]] = {}
    for code in V3_CODES:
        g_docs = {r["sample_id"] for r in rows if any(f["code"] == code for f in r["output"]["findings"])}
        p_docs = {r["sample_id"] for r in rows if any(f["code"] == code for f in preds[r["sample_id"]]["findings"])}
        g_ev = {x for x in gold_pairs if x[1] == code}
        p_ev = {x for x in pred_pairs if x[1] == code}
        per_code[code] = {
            "support_docs": len(g_docs),
            "pred_docs": len(p_docs),
            "doc_tp": len(g_docs & p_docs),
            "doc_f1": _f1(len(g_docs & p_docs), len(p_docs - g_docs), len(g_docs - p_docs)),
            "evidence_f1": _f1(len(g_ev & p_ev), len(p_ev - g_ev), len(g_ev - p_ev)),
        }

    return {
        "n": len(rows),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(tp / max(1, tp + fp), 4),
        "recall": round(tp / max(1, tp + fn), 4),
        "f1": _f1(tp, fp, fn),
        "accuracy": round((tp + tn) / max(1, len(rows)), 4),
        "missed": fn,
        "false_alarms": fp,
        "exact_match": exact,
        "exact_match_rate": round(exact / max(1, len(rows)), 4),
        "evidence_f1": _f1(len(gold_pairs & pred_pairs), len(pred_pairs - gold_pairs), len(gold_pairs - pred_pairs)),
        "per_code": per_code,
    }


def run_single_model(model_key: str) -> dict[str, Any]:
    spec = MODEL_SPECS[model_key]
    model_dir: Path = spec["dir"]
    kind: str = spec["kind"]
    proc = psutil.Process()
    rss_before_load_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
    vncorenlp_load_sec: float | None = None

    t_load0 = time.perf_counter()
    if kind == "v3":
        from phobert_v3_inference import PhoBertV3TypeAClassifier

        classifier: Any = PhoBertV3TypeAClassifier(model_dir=model_dir, segmenter_dir=VNCORENLP_DIR)
    elif kind == "tfidf_v4":
        from tfidf_v4 import TfidfV4Classifier

        classifier = TfidfV4Classifier(model_dir=model_dir)
    else:
        from modeling_v4 import JobShieldV4Classifier

        meta = json.loads((model_dir / "model_meta.json").read_text(encoding="utf-8"))
        segmenter = None
        if meta.get("requires_word_segmenter", False):
            import py_vncorenlp

            t_vn0 = time.perf_counter()
            seg_path = VNCORENLP_DIR.resolve()
            with contextlib.chdir(seg_path):
                segmenter = py_vncorenlp.VnCoreNLP(annotators=["wseg"], save_dir=str(seg_path))
            vncorenlp_load_sec = round(time.perf_counter() - t_vn0, 3)
        classifier = JobShieldV4Classifier(model_dir=model_dir, segmenter=segmenter)
    cold_load_sec = round(time.perf_counter() - t_load0, 3)
    rss_after_load_mb = round(proc.memory_info().rss / (1024 * 1024), 1)

    val_rows = _read_jsonl(DATA_V4_DIR / "validation.jsonl")
    test_v4_rows = _read_jsonl(DATA_V4_DIR / "test.jsonl")
    test_v3_rows = _read_jsonl(DATA_V3_DIR / "test.jsonl")
    prov_v3 = {r["sample_id"]: r for r in _read_jsonl(DATA_V3_DIR / "provenance.jsonl")}
    v2_subset_rows = [r for r in test_v3_rows if prov_v3[r["sample_id"]].get("v2_test_subset")]

    # Warm-up 1 mẫu ngoài phép đo latency
    if kind == "v3":
        warm_sents, _ = split_segments_v3_with_offsets(val_rows[0]["raw_text"])
        _ = classifier.predict(warm_sents)
    else:
        _ = classifier.predict(raw_text=val_rows[0]["raw_text"])

    # 1) Validation Parity (142 mẫu)
    val_preds: dict[str, dict[str, Any]] = {}
    val_segs: dict[str, list[SegmentV2]] = {}
    for r in val_rows:
        sid = r["sample_id"]
        if kind == "v3":
            ai_in, segs = split_segments_v3_with_offsets(r["raw_text"])
            val_preds[sid] = classifier.predict(ai_in)
            val_segs[sid] = segs
        else:
            val_segs[sid] = split_segments_v2(r["raw_text"])
            val_preds[sid] = classifier.predict(raw_text=r["raw_text"])

    val_summary = _score_v4_validation(val_rows, val_preds, val_segs)
    val_parity_ok: bool | None = None
    if model_key in EXPECTED_VAL_PARITY:
        exp_t = EXPECTED_VAL_PARITY[model_key]
        got_t = (
            val_summary["fp_tc1"],
            val_summary["fp_tc2"],
            val_summary["tp"],
            val_summary["fn"],
            val_summary["span_f1"],
            val_summary["exact_match"],
        )
        assert got_t == exp_t, f"Validation parity lệch cho {model_key}: got={got_t}, expected={exp_t}"
        val_parity_ok = True

    # 2) PQ-v2 (143 mẫu) + Đo Latency + Đo Peak RSS
    pq_preds: dict[str, dict[str, Any]] = {}
    pq_segs: dict[str, list[SegmentV2]] = {}
    all_ms: list[float] = []
    by_len_ms: dict[str, list[float]] = {"short": [], "medium": [], "long": []}
    by_group_ms: dict[str, list[float]] = {"ood": [], "tc2_clean": [], "suspicious": []}
    max_sampled_rss = proc.memory_info().rss
    invariant_violations = 0

    for r in test_v4_rows:
        sid = r["sample_id"]
        raw_text = r["raw_text"]
        l_bin = _length_bin(raw_text)
        g_bin = (
            "ood"
            if r["domain_label"] == "ood"
            else ("suspicious" if r["overall_label"] == "suspicious" else "tc2_clean")
        )

        if kind == "v3":
            t0 = time.perf_counter()
            ai_in, segs = split_segments_v3_with_offsets(raw_text)
            pred = classifier.predict(ai_in)
            dt_ms = (time.perf_counter() - t0) * 1000.0
        else:
            segs = split_segments_v2(raw_text)
            t0 = time.perf_counter()
            pred = classifier.predict(raw_text=raw_text)
            dt_ms = (time.perf_counter() - t0) * 1000.0

        max_sampled_rss = max(max_sampled_rss, proc.memory_info().rss)
        if not _validate_prediction_invariants(pred, {s["id"] for s in segs}):
            invariant_violations += 1

        pq_preds[sid] = pred
        pq_segs[sid] = segs
        all_ms.append(dt_ms)
        by_len_ms[l_bin].append(dt_ms)
        by_group_ms[g_bin].append(dt_ms)

    mem_info = proc.memory_info()
    os_peak_wset_mb = round(getattr(mem_info, "peak_wset", max_sampled_rss) / (1024 * 1024), 1)
    max_sampled_rss_mb = round(max_sampled_rss / (1024 * 1024), 1)

    ood_pass_l1: int | None = None
    if kind != "v3":
        ood_pass_l1 = 0
        tau_dom = float(classifier.thresholds["tau_domain"])
        temps = classifier.thresholds.get("temperatures", {"domain": 1.0, "doc": 1.0, "seg": 1.0})
        for r in test_v4_rows:
            if r["domain_label"] != "ood":
                continue
            raw_out = classifier.predict_logits(raw_text=r["raw_text"])
            p_dom, _, _ = apply_temperature_scaling(
                [raw_out["domain_logit"]], [raw_out["doc_logits"]], [raw_out["seg_logits"]], temps
            )
            if p_dom[0] >= tau_dom:
                ood_pass_l1 += 1

    pq_metrics = _score_pq_v2(test_v4_rows, pq_preds, pq_segs, ood_pass_l1=ood_pass_l1)

    # 3) Đối chiếu lịch sử test-v3-64 & v2_test_subset (30 mẫu)
    v3_preds: dict[str, dict[str, Any]] = {}
    for r in test_v3_rows:
        sid = r["sample_id"]
        if kind == "v3":
            v3_preds[sid] = classifier.predict(normalize_sentences(r))
        else:
            v3_preds[sid] = classifier.predict(sentences=r["input"]["sentences"], raw_text=None)

    return {
        "model_key": model_key,
        "label": spec["label"],
        "kind": kind,
        "validation_parity": {**val_summary, "parity_ok": val_parity_ok},
        "invariant_violations": invariant_violations,
        "pq_v2": pq_metrics,
        "test_v3_64": _score_v3_slice(test_v3_rows, v3_preds),
        "v2_subset_30": _score_v3_slice(v2_subset_rows, v3_preds),
        "cpu_benchmark": {
            "cold_load_sec": cold_load_sec,
            "vncorenlp_load_sec": vncorenlp_load_sec,
            "rss_before_load_mb": rss_before_load_mb,
            "rss_after_load_mb": rss_after_load_mb,
            "max_sampled_rss_mb": max_sampled_rss_mb,
            "os_peak_wset_mb": os_peak_wset_mb,
            "overall": _latency_stats(all_ms),
            "by_length": {k: _latency_stats(v) for k, v in by_len_ms.items()},
            "by_group": {k: _latency_stats(v) for k, v in by_group_ms.items()},
        },
    }


def _pct(val: float) -> str:
    return f"{val * 100:.2f}%"


def _build_report(payload: dict[str, Any]) -> str:
    models: dict[str, Any] = payload["models"]
    order = list(MODEL_SPECS.keys())

    lines: list[str] = [
        "# Báo cáo Đối đầu 5 Mô hình JobShield (`v3` vs `v4`) trên `PQ-v2` & `test-v3-64`",
        "",
        f"- **Thời điểm chạy:** `{payload['generated_at_utc']}`",
        f"- **Môi trường CPU:** `{payload['environment']['platform']}` · Python `{payload['environment']['python']}` · Torch `{payload['environment']['torch']}` · Transformers `{payload['environment']['transformers']}`",
        f"- **Dữ liệu kiểm chứng:** `PQ-v2` (`143` mẫu: `47` `ood`, `45` tuyển dụng sạch, `51` lừa đảo) + `test-v3-64` (`64` mẫu) + `v2_test_subset` (`30` mẫu)",
        f"- **Ngưỡng trần triển khai:** `FPR_TC1 ≤ 5,00%`, `FPR_TC2 ≤ 5,00%`, `Peak RAM ≤ 2.560 MB` (`2,5 GB`)",
        "",
        "## 1. Bảng Đối đầu Tổng hợp trên `PQ-v2` (`143` mẫu nguyên văn `raw_text`)",
        "",
        "| Mô hình | `FPR_TC1` (`ood`, /47) | `FPR_TC2` (Sạch, /45) | `Precision` | `Recall` (/51) | `F1` | `Miss` / `FA` | `Seg SpanF1` | `Char Highlight F1` | `Spillover` | `Exact` (/143) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key in order:
        m = models[key]
        pq = m["pq_v2"]
        ov = pq["overall"]
        tc4 = pq["tc4"]
        lines.append(
            f"| `{key}` | {_pct(pq['tc1']['fpr_tc1'])} ({pq['tc1']['fp_tc1']}/{pq['n_ood']}) "
            f"| {_pct(pq['tc2']['fpr_tc2'])} ({pq['tc2']['fp_tc2']}/{pq['n_tc2']}) "
            f"| {_pct(ov['precision'])} | {_pct(ov['recall'])} ({ov['tp']}/{pq['n_pos']}) "
            f"| **{ov['f1']:.4f}** | {ov['misses']} / {ov['false_alarms']} "
            f"| {tc4['segment_span_f1']:.4f} | {tc4['char_micro_f1']:.4f} "
            f"| {_pct(tc4['clean_spillover_rate'])} | {tc4['exact_match']}/{pq['n_total']} |"
        )

    lines.extend(
        [
            "",
            "## 2. Phân rã Chất lượng `TC3` & `TC4` theo Chiều dài, Kênh, Nguồn và Mã `G01`–`G08`",
            "",
            "| Mô hình | `posting` Recall | `message` Recall | `short` Recall | `medium` Recall | `long` Recall | Exact Code Set (/51) | Core Covered (/51) | Spurious Code (/51) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for key in order:
        pq = models[key]["pq_v2"]
        rb = pq["recall_breakdown"]
        tc4 = pq["tc4"]
        ch_p = rb["by_channel"].get("posting", {"tp": 0, "total": 0, "recall": 0.0})
        ch_m = rb["by_channel"].get("message", {"tp": 0, "total": 0, "recall": 0.0})
        ln_s = rb["by_length"].get("short", {"tp": 0, "total": 0, "recall": 0.0})
        ln_m = rb["by_length"].get("medium", {"tp": 0, "total": 0, "recall": 0.0})
        ln_l = rb["by_length"].get("long", {"tp": 0, "total": 0, "recall": 0.0})
        lines.append(
            f"| `{key}` | {_pct(ch_p['recall'])} ({ch_p['tp']}/{ch_p['total']}) "
            f"| {_pct(ch_m['recall'])} ({ch_m['tp']}/{ch_m['total']}) "
            f"| {_pct(ln_s['recall'])} ({ln_s['tp']}/{ln_s['total']}) "
            f"| {_pct(ln_m['recall'])} ({ln_m['tp']}/{ln_m['total']}) "
            f"| {_pct(ln_l['recall'])} ({ln_l['tp']}/{ln_l['total']}) "
            f"| {tc4['exact_code_set_match']}/{pq['n_pos']} "
            f"| {tc4['core_code_covered']}/{pq['n_pos']} "
            f"| {tc4['spurious_code_cases']}/{pq['n_pos']} |"
        )

    lines.extend(
        [
            "",
            "### `Doc F1` theo từng mã `G01`–`G08` trên `PQ-v2`",
            "",
            "| Mô hình | `G01` | `G02` | `G03` | `G04` | `G05` | `G06` | `G07` | `G08` |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for key in order:
        pc = models[key]["pq_v2"]["per_code"]
        vals = " | ".join(f"{pc[c]['doc_f1']:.3f}" for c in CODES)
        lines.append(f"| `{key}` | {vals} |")

    lines.extend(
        [
            "",
            "## 3. Đối chiếu Lịch sử trên `test-v3-64` (`64` mẫu) & `v2_test_subset` (`30` mẫu)",
            "",
            "| Mô hình | `v3-64` P | `v3-64` R | `v3-64` F1 | `v3-64` Miss/FA | `v3-64` EvF1 | `v3-64` Exact | `v2-30` F1 | `v2-30` Miss/FA | `v2-30` Exact |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for key in order:
        s64 = models[key]["test_v3_64"]
        s30 = models[key]["v2_subset_30"]
        lines.append(
            f"| `{key}` | {_pct(s64['precision'])} | {_pct(s64['recall'])} | **{s64['f1']:.4f}** "
            f"| {s64['missed']} / {s64['false_alarms']} | {s64['evidence_f1']:.4f} | {s64['exact_match']}/64 "
            f"| **{s30['f1']:.4f}** | {s30['missed']} / {s30['false_alarms']} | {s30['exact_match']}/30 |"
        )

    lines.extend(
        [
            "",
            "## 4. Benchmark CPU & RAM Cô lập (143 mẫu `PQ-v2`)",
            "",
            "| Mô hình | Cold Load (s) | VnCoreNLP (s) | Mean (ms) | `p50` (ms) | `p95` (ms) | `max` (ms) | `long p95` (ms) | Sampled RSS (MB) | OS Peak WSet (MB) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for key in order:
        bm = models[key]["cpu_benchmark"]
        ov = bm["overall"]
        lp95 = bm["by_length"]["long"]["p95_ms"]
        vnc = f"{bm['vncorenlp_load_sec']:.3f}" if bm["vncorenlp_load_sec"] is not None else "—"
        lines.append(
            f"| `{key}` | {bm['cold_load_sec']:.3f} | {vnc} | {ov['mean_ms']:.1f} | {ov['p50_ms']:.1f} "
            f"| {ov['p95_ms']:.1f} | {ov['max_ms']:.1f} | {lp95:.1f} | {bm['max_sampled_rss_mb']:.1f} | {bm['os_peak_wset_mb']:.1f} |"
        )

    lines.extend(["", "## 5. Danh sách Ca lỗi trên `PQ-v2`", ""])
    for key in order:
        err = models[key]["pq_v2"]["error_cases"]
        lines.append(
            f"### `{key}` (`FP_TC1={len(err['fp_tc1'])}`, `FP_TC2={len(err['fp_tc2'])}`, `FN={len(err['fn'])}`)"
        )
        for bucket, label in (("fp_tc1", "FP_TC1"), ("fp_tc2", "FP_TC2"), ("fn", "FN")):
            for item in err[bucket]:
                codes_info = item.get("predicted_codes", item.get("expected_codes", []))
                lines.append(
                    f"- **{label}** `{item['sample_id']}` (`{item['channel']}`/`{item['origin']}`, codes=`{codes_info}`): {item['preview']}"
                )
        lines.append("")

    return "\n".join(lines) + "\n"


def run_all() -> None:
    integrity = verify_integrity()
    models_out: dict[str, Any] = {}

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        for model_key in MODEL_SPECS:
            out_json = tmp_path / f"{model_key}.json"
            cmd = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--single-model",
                model_key,
                "--out-json",
                str(out_json),
            ]
            print(f"[RUN] {model_key}...", flush=True)
            subprocess.run(cmd, check=True)
            res = json.loads(out_json.read_text(encoding="utf-8"))
            models_out[model_key] = res
            pq = res["pq_v2"]
            bm = res["cpu_benchmark"]
            print(
                f"[OK] {model_key}: PQ-v2 F1={pq['overall']['f1']:.4f} "
                f"(FPR_TC1={_pct(pq['tc1']['fpr_tc1'])}, FPR_TC2={_pct(pq['tc2']['fpr_tc2'])}, "
                f"Recall={_pct(pq['overall']['recall'])}, SpanF1={pq['tc4']['segment_span_f1']:.4f}) | "
                f"CPU p50={bm['overall']['p50_ms']}ms, PeakWSet={bm['os_peak_wset_mb']}MB",
                flush=True,
            )

    import sklearn
    import torch
    import transformers

    payload = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "scikit_learn": sklearn.__version__,
            "psutil": psutil.__version__,
        },
        "integrity_sha256": integrity,
        "models": models_out,
    }

    (SCRIPT_DIR / "results.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (SCRIPT_DIR / "REPORT.md").write_text(_build_report(payload), encoding="utf-8")
    print(f"[DONE] Đã ghi {SCRIPT_DIR / 'results.json'} và {SCRIPT_DIR / 'REPORT.md'}")


def main() -> None:
    parser = ArgumentParser(description="Chấm đối đầu 5 mô hình JobShield (v3 vs v4).")
    parser.add_argument("--single-model", choices=list(MODEL_SPECS.keys()), default=None)
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args()

    if args.single_model is not None:
        result = run_single_model(args.single_model)
        encoded = json.dumps(result, ensure_ascii=False)
        if args.out_json is not None:
            args.out_json.write_text(encoded, encoding="utf-8")
        else:
            print(encoded)
        return

    run_all()


if __name__ == "__main__":
    main()

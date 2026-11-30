"""Tiền xử lý dòng chảy, cửa sổ trượt 10k ký tự, giải mã 3 tầng và khóa ngưỡng JobShield v4."""

from __future__ import annotations

import math
import random
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from scipy.optimize import minimize_scalar

from segment_splitter_v2 import SegmentV2, split_segments_v2

CODES: tuple[str, ...] = ("G01", "G02", "G03", "G04", "G05", "G06", "G07", "G08")
CODE_TO_IDX: dict[str, int] = {code: idx for idx, code in enumerate(CODES)}
MAX_RAW_CHARS = 10_000

_CHAT_ABBREV_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bkhông\b", re.IGNORECASE), "ko"),
    (re.compile(r"\bđược\b", re.IGNORECASE), "dc"),
    (re.compile(r"\bchuyển khoản\b", re.IGNORECASE), "ck"),
    (re.compile(r"\btài khoản\b", re.IGNORECASE), "tk"),
    (re.compile(r"\bcộng tác viên\b", re.IGNORECASE), "ctv"),
    (re.compile(r"\bnhân viên\b", re.IGNORECASE), "nv"),
    (re.compile(r"\bliên hệ\b", re.IGNORECASE), "lh"),
)
_MONEY_THOUSAND_RE = re.compile(r"\b(\d{2,4})[.,]000\s*(?:đ|vnđ|vnd|đồng)\b", re.IGNORECASE)
_MONEY_MILLION_RE = re.compile(r"\b(\d{1,2})[.,]000[.,]000\s*(?:đ|vnđ|vnd|đồng)\b", re.IGNORECASE)


def _strip_vi_accents(text: str) -> str:
    replaced = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", replaced)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def augment_vietnamese_text(text: str, rng: random.Random) -> str:
    """Biến hóa chữ tự nhiên (viết tắt chat, tiền tệ, bỏ dấu) chỉ dùng khi train."""
    out = text
    changed = False
    if rng.random() < 0.65:
        for pattern, repl in _CHAT_ABBREV_RULES:
            if rng.random() < 0.5:
                out = pattern.sub(repl, out)
                changed = True
    if rng.random() < 0.65:
        out = _MONEY_MILLION_RE.sub(r"\1tr", out)
        out = _MONEY_THOUSAND_RE.sub(r"\1k", out)
        changed = True
    if rng.random() < 0.55 or not changed:
        out = _strip_vi_accents(out)
    return out if out.strip() else text


def maybe_augment_segment_texts(
    seg_texts: Sequence[str],
    rng: random.Random,
    enable: bool = True,
    aug_prob: float = 0.18,
) -> list[str]:
    """Trộn ngẫu nhiên tỷ lệ aug_prob câu/văn bản thành dạng chat không dấu khi train."""
    if not enable or rng.random() >= aug_prob:
        return list(seg_texts)
    return [
        augment_vietnamese_text(t, rng) if rng.random() < 0.7 else t
        for t in seg_texts
    ]


def build_phobert_segment_cache(
    rows: Sequence[Mapping[str, Any]],
    segmenter: Any,
    seed: int = 42,
    num_aug_variants: int = 2,
) -> dict[str, list[list[str]]]:
    """Tiền tính VnCoreNLP đầu phiên cho bản gốc + các biến thể tăng cường của PhoBERT."""
    rng = random.Random(seed)
    cache: dict[str, list[list[str]]] = {}
    for row in rows:
        sid = str(row["sample_id"])
        segs = split_segments_v2(row["raw_text"])
        orig_texts = [s["text"] for s in segs]
        variants: list[list[str]] = [
            [" ".join(segmenter.word_segment(t)) for t in orig_texts]
        ]
        for _ in range(num_aug_variants):
            aug_texts = [augment_vietnamese_text(t, rng) for t in orig_texts]
            variants.append([" ".join(segmenter.word_segment(t)) for t in aug_texts])
        cache[sid] = variants
    return cache


def extract_v4_targets(
    row: Mapping[str, Any],
    segments: Sequence[SegmentV2],
) -> dict[str, Any]:
    """Ánh xạ nhãn chuẩn Dataset v4 (domain_label + evidence_spans) sang 3 tầng."""
    domain_label = row["domain_label"]
    if domain_label not in {"recruitment", "ood"}:
        raise ValueError(f"domain_label không hợp lệ: {domain_label!r}")

    spans = row.get("evidence_spans", [])
    if domain_label == "ood" and spans:
        raise ValueError(f"Mẫu ood {row.get('sample_id')} không được phép có evidence_spans.")

    y_domain = 1.0 if domain_label == "recruitment" else 0.0
    y_doc = [0.0] * len(CODES)
    y_seg = [[0.0] * len(CODES) for _ in segments]

    for sp in spans:
        c_idx = CODE_TO_IDX[sp["code"]]
        y_doc[c_idx] = 1.0
        sp_s, sp_e = int(sp["start"]), int(sp["end"])
        for seg_idx, seg in enumerate(segments):
            if max(seg["start"], sp_s) < min(seg["end"], sp_e):
                y_seg[seg_idx][c_idx] = 1.0

    return {"y_domain": y_domain, "y_doc": y_doc, "y_seg": y_seg}


def _probe_special_layout(tokenizer: Any) -> tuple[int, int]:
    """Đo số token đặc biệt mở đầu và tổng chi phí special tokens của tokenizer."""
    sentinel = -999999
    wrapped = tokenizer.build_inputs_with_special_tokens([sentinel])
    prefix_len = wrapped.index(sentinel)
    special_overhead = len(wrapped) - 1
    return prefix_len, special_overhead


def encode_document_windows(
    segments: Sequence[SegmentV2],
    tokenizer: Any,
    max_length: int = 256,
    presegmented_texts: Sequence[str] | None = None,
    segmenter: Any | None = None,
) -> dict[str, Any]:
    """Ghép dòng chảy </s> theo ranh giới dòng và cắt cửa sổ trượt gối đầu ~25%."""
    if not segments:
        raise ValueError("Danh sách segments không được rỗng.")
    total_chars = sum(len(s["text"]) for s in segments)
    if total_chars > MAX_RAW_CHARS:
        raise ValueError(f"Tổng độ dài ký tự vượt trần {MAX_RAW_CHARS}: {total_chars}")

    if presegmented_texts is not None:
        if len(presegmented_texts) != len(segments):
            raise ValueError("presegmented_texts phải khớp số lượng segments.")
        texts = list(presegmented_texts)
    elif segmenter is not None:
        texts = [" ".join(segmenter.word_segment(s["text"])) for s in segments]
    else:
        texts = [s["text"] for s in segments]

    prefix_len, special_overhead = _probe_special_layout(tokenizer)
    window_inner = max_length - special_overhead
    if window_inner <= 8:
        raise ValueError(f"max_length={max_length} quá nhỏ so với special tokens.")
    stride = max(1, (window_inner * 3) // 4)

    sep_id = tokenizer.sep_token_id
    unk_id = tokenizer.unk_token_id if tokenizer.unk_token_id is not None else 0

    doc_token_ids: list[int] = []
    seg_token_spans: list[tuple[int, int]] = []
    for idx, (seg, text) in enumerate(zip(segments, texts, strict=True)):
        if idx > 0 and seg["line_index"] != segments[idx - 1]["line_index"] and sep_id is not None:
            doc_token_ids.append(int(sep_id))
        tok_ids = tokenizer.encode(text, add_special_tokens=False)
        if not tok_ids:
            tok_ids = [int(unk_id)]
        tok_start = len(doc_token_ids)
        doc_token_ids.extend(int(t) for t in tok_ids)
        tok_end = len(doc_token_ids)
        seg_token_spans.append((tok_start, tok_end))

    total_tokens = len(doc_token_ids)
    windows: list[dict[str, Any]] = []
    pos = 0
    while pos < total_tokens:
        end = min(total_tokens, pos + window_inner)
        input_ids = tokenizer.build_inputs_with_special_tokens(doc_token_ids[pos:end])
        assert len(input_ids) <= max_length
        windows.append({"input_ids": input_ids, "doc_start": pos, "doc_end": end})
        if end >= total_tokens:
            break
        pos += stride

    return {
        "total_tokens": total_tokens,
        "prefix_len": prefix_len,
        "seg_token_spans": seg_token_spans,
        "windows": windows,
    }


def decode_v4_predictions(
    p_domain: float,
    p_doc: Sequence[float],
    p_seg: Sequence[Sequence[float]],
    segment_ids: Sequence[str],
    thresholds: Mapping[str, Any],
) -> dict[str, Any]:
    """Giải mã 3 tầng + lọc gọn tối đa 1-2 mã/câu + bảo toàn bất biến 0% lỗi 502."""
    if not segment_ids or p_domain < float(thresholds["tau_domain"]):
        return {"label": "not_detected", "findings": []}

    tau_doc = thresholds["tau_doc"]
    tau_seg = thresholds["tau_seg"]
    tau_seg_floor = float(thresholds["tau_seg_floor"])

    active_indices = [
        k for k, code in enumerate(CODES) if float(p_doc[k]) >= float(tau_doc[code])
    ]
    if not active_indices:
        return {"label": "not_detected", "findings": []}

    num_segs = len(segment_ids)
    p_final = [
        [float(p_doc[k]) * float(p_seg[i][k]) for k in range(len(CODES))]
        for i in range(num_segs)
    ]

    raw_by_seg: dict[int, list[tuple[int, float]]] = {}
    for k in active_indices:
        code = CODES[k]
        t_seg = float(tau_seg[code])
        hits = [i for i in range(num_segs) if p_final[i][k] >= t_seg]
        if not hits:
            best_i = max(range(num_segs), key=lambda i: p_final[i][k])
            if p_final[best_i][k] >= tau_seg_floor:
                hits = [best_i]
        for i in hits:
            raw_by_seg.setdefault(i, []).append((k, p_final[i][k]))

    g08_idx = CODE_TO_IDX["G08"]
    evidence_by_code: dict[str, list[str]] = {}
    for i in range(num_segs):
        cands = raw_by_seg.get(i)
        if not cands:
            continue
        non_g08 = [item for item in cands if item[0] != g08_idx]
        if non_g08:
            cands = non_g08
        cands.sort(key=lambda item: item[1], reverse=True)
        chosen = [cands[0][0]]
        if (
            len(cands) >= 2
            and cands[0][0] != g08_idx
            and cands[1][0] != g08_idx
            and cands[0][1] >= 0.80
            and cands[1][1] >= 0.80
            and (cands[0][1] - cands[1][1]) <= 0.10
        ):
            chosen.append(cands[1][0])
        for k in chosen:
            evidence_by_code.setdefault(CODES[k], []).append(segment_ids[i])

    findings = [
        {"code": code, "evidence_sentence_ids": evidence_by_code[code]}
        for code in CODES
        if evidence_by_code.get(code)
    ]
    return {
        "label": "suspicious" if findings else "not_detected",
        "findings": findings,
    }


def _sigmoid_np(x: np.ndarray) -> np.ndarray:
    x_clip = np.clip(x, -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-x_clip))


def _fit_single_temperature(logits: np.ndarray, targets: np.ndarray) -> float:
    if logits.size == 0:
        return 1.0

    def _nll(temp: float) -> float:
        scaled = logits / temp
        loss = np.maximum(scaled, 0.0) - scaled * targets + np.log1p(np.exp(-np.abs(scaled)))
        return float(np.mean(loss))

    res = minimize_scalar(_nll, bounds=(0.25, 5.0), method="bounded")
    return round(float(res.x), 4)


def fit_temperature_scaling(
    val_rows: Sequence[Mapping[str, Any]],
    dom_logits: Sequence[float],
    doc_logits: Sequence[Sequence[float]],
    seg_logits_by_doc: Sequence[Sequence[Sequence[float]]],
) -> dict[str, float]:
    """Hiệu chuẩn 3 nhiệt độ (domain, doc, seg) riêng trên validation."""
    y_dom = np.asarray(
        [1.0 if r["domain_label"] == "recruitment" else 0.0 for r in val_rows], dtype=np.float64
    )
    t_dom = _fit_single_temperature(np.asarray(dom_logits, dtype=np.float64), y_dom)

    y_doc = []
    seg_l_list: list[np.ndarray] = []
    seg_y_list: list[np.ndarray] = []
    for r, s_logits in zip(val_rows, seg_logits_by_doc, strict=True):
        segs = split_segments_v2(r["raw_text"])
        tgt = extract_v4_targets(r, segs)
        y_doc.append(tgt["y_doc"])
        if r["domain_label"] == "recruitment" and len(segs) > 0:
            seg_l_list.append(np.asarray(s_logits, dtype=np.float64).reshape(-1))
            seg_y_list.append(np.asarray(tgt["y_seg"], dtype=np.float64).reshape(-1))

    t_doc = _fit_single_temperature(
        np.asarray(doc_logits, dtype=np.float64).reshape(-1),
        np.asarray(y_doc, dtype=np.float64).reshape(-1),
    )
    t_seg = (
        _fit_single_temperature(np.concatenate(seg_l_list), np.concatenate(seg_y_list))
        if seg_l_list
        else 1.0
    )
    return {"domain": t_dom, "doc": t_doc, "seg": t_seg}


def apply_temperature_scaling(
    dom_logits: Sequence[float],
    doc_logits: Sequence[Sequence[float]],
    seg_logits_by_doc: Sequence[Sequence[Sequence[float]]],
    temperatures: Mapping[str, float],
) -> tuple[list[float], list[list[float]], list[list[list[float]]]]:
    """Áp nhiệt độ và sigmoid trả xác suất đã hiệu chuẩn."""
    t_dom = float(temperatures.get("domain", 1.0))
    t_doc = float(temperatures.get("doc", 1.0))
    t_seg = float(temperatures.get("seg", 1.0))

    p_dom = _sigmoid_np(np.asarray(dom_logits, dtype=np.float64) / t_dom).tolist()
    p_doc = _sigmoid_np(np.asarray(doc_logits, dtype=np.float64) / t_doc).tolist()
    p_seg = [
        _sigmoid_np(np.asarray(s_l, dtype=np.float64) / t_seg).tolist()
        for s_l in seg_logits_by_doc
    ]
    return p_dom, p_doc, p_seg


def _eval_thresholds_on_val(
    val_items: Sequence[dict[str, Any]],
    p_dom: Sequence[float],
    p_doc: Sequence[Sequence[float]],
    p_seg: Sequence[Sequence[list[float]]],
    thresholds: Mapping[str, Any],
) -> dict[str, Any]:
    fp_tc1 = 0
    fp_tc2 = 0
    tp = 0
    fn = 0
    span_tp = 0
    span_fp = 0
    span_fn = 0
    exact_match = 0
    ood_pass_l1 = 0
    fp_by_code: dict[str, int] = {c: 0 for c in CODES}

    tau_dom = float(thresholds["tau_domain"])
    for item, pd_i, pdoc_i, pseg_i in zip(val_items, p_dom, p_doc, p_seg, strict=True):
        if item["domain_label"] == "ood" and pd_i >= tau_dom:
            ood_pass_l1 += 1

        out = decode_v4_predictions(pd_i, pdoc_i, pseg_i, item["seg_ids"], thresholds)
        pred_pos = out["label"] == "suspicious"
        pred_pairs = {
            (f["code"], sid) for f in out["findings"] for sid in f["evidence_sentence_ids"]
        }
        gold_pairs = item["gold_pairs"]

        if item["domain_label"] == "ood":
            if pred_pos:
                fp_tc1 += 1
                for f in out["findings"]:
                    fp_by_code[f["code"]] += 1
        elif item["is_pos"]:
            if pred_pos:
                tp += 1
            else:
                fn += 1
        else:
            if pred_pos:
                fp_tc2 += 1
                for f in out["findings"]:
                    fp_by_code[f["code"]] += 1

        if pred_pos == item["is_pos"] and pred_pairs == gold_pairs:
            exact_match += 1

        span_tp += len(pred_pairs & gold_pairs)
        span_fp += len(pred_pairs - gold_pairs)
        span_fn += len(gold_pairs - pred_pairs)

    n_pos = tp + fn
    recall = tp / max(1, n_pos)
    span_denom = 2 * span_tp + span_fp + span_fn
    span_f1 = (2.0 * span_tp / span_denom) if span_denom > 0 else 0.0
    score = 0.5 * recall + 0.5 * span_f1
    return {
        "fp_tc1": fp_tc1,
        "fp_tc2": fp_tc2,
        "ood_pass_l1": ood_pass_l1,
        "tp": tp,
        "fn": fn,
        "exact_match": exact_match,
        "overall_recall": round(recall, 4),
        "span_f1": round(span_f1, 4),
        "score": score,
        "rank_key": (score, exact_match, -(fp_tc1 + fp_tc2)),
        "fp_by_code": fp_by_code,
    }


def optimize_v4_thresholds(
    val_rows: Sequence[Mapping[str, Any]],
    p_dom: Sequence[float],
    p_doc: Sequence[Sequence[float]],
    p_seg: Sequence[Sequence[list[float]]],
    temperatures: Mapping[str, float] | None = None,
    max_fpr: float = 0.05,
) -> dict[str, Any]:
    """Khóa ngưỡng 2 lớp bảo vệ trên validation: cứng FPR <= max_fpr cho cả TC1 và TC2."""
    val_items: list[dict[str, Any]] = []
    for r in val_rows:
        segs = split_segments_v2(r["raw_text"])
        tgt = extract_v4_targets(r, segs)
        gold_pairs = {
            (CODES[k], segs[i]["id"])
            for i in range(len(segs))
            for k in range(len(CODES))
            if tgt["y_seg"][i][k] > 0.5
        }
        val_items.append(
            {
                "domain_label": r["domain_label"],
                "is_pos": r["overall_label"] == "suspicious",
                "seg_ids": [s["id"] for s in segs],
                "gold_pairs": gold_pairs,
            }
        )

    ood_idx = [i for i, it in enumerate(val_items) if it["domain_label"] == "ood"]
    tc2_idx = [
        i for i, it in enumerate(val_items)
        if it["domain_label"] == "recruitment" and not it["is_pos"]
    ]
    pos_idx = [i for i, it in enumerate(val_items) if it["is_pos"]]

    max_fp_tc1 = int(math.floor(max_fpr * len(ood_idx))) if ood_idx else 0
    max_fp_tc2 = int(math.floor(max_fpr * len(tc2_idx))) if tc2_idx else 0
    max_ood_l1 = max(3, int(math.ceil(0.06 * len(ood_idx)))) if ood_idx else 0

    # Lớp 1: chọn tau_domain chặn sớm ood nhưng giữ >= 97% mẫu dương
    best_tau_dom = 0.50
    best_dom_key: tuple[int, float, int, float] | None = None
    l1_feasible_exists = False
    for step in range(10, 91, 2):
        tau = round(step / 100.0, 2)
        ood_pass = sum(1 for i in ood_idx if p_dom[i] >= tau)
        pos_rec = sum(1 for i in pos_idx if p_dom[i] >= tau) / max(1, len(pos_idx))
        feasible = 1 if (ood_pass <= max_ood_l1 and pos_rec >= 0.97) else 0
        if feasible:
            l1_feasible_exists = True
        key = (feasible, pos_rec if feasible else -float(ood_pass), -ood_pass, -abs(tau - 0.5))
        if best_dom_key is None or key > best_dom_key:
            best_dom_key = key
            best_tau_dom = tau

    thresholds: dict[str, Any] = {
        "temperatures": dict(temperatures or {"domain": 1.0, "doc": 1.0, "seg": 1.0}),
        "tau_domain": best_tau_dom,
        "tau_doc": {c: 0.45 for c in CODES},
        "tau_seg": {c: 0.30 for c in CODES},
        "tau_seg_floor": 0.25,
    }

    def _is_valid(m: Mapping[str, Any]) -> bool:
        return m["fp_tc1"] <= max_fp_tc1 and m["fp_tc2"] <= max_fp_tc2

    def _is_dom_valid(tau_d: float) -> bool:
        if not l1_feasible_exists:
            return True
        return sum(1 for i in ood_idx if p_dom[i] >= tau_d) <= max_ood_l1

    # Giai đoạn A: siết ngưỡng đến khi đạt cứng trần FPR_TC1 và FPR_TC2
    cur_metrics = _eval_thresholds_on_val(val_items, p_dom, p_doc, p_seg, thresholds)
    for _ in range(25):
        if _is_valid(cur_metrics):
            break
        candidates: list[dict[str, Any]] = []
        if cur_metrics["fp_tc1"] > max_fp_tc1 and thresholds["tau_domain"] < 0.95:
            candidates.append(
                {**thresholds, "tau_domain": min(0.95, round(thresholds["tau_domain"] + 0.03, 2))}
            )
        worst_code = max(CODES, key=lambda c: cur_metrics["fp_by_code"][c])
        if cur_metrics["fp_by_code"][worst_code] > 0 and thresholds["tau_doc"][worst_code] < 0.95:
            candidates.append(
                {
                    **thresholds,
                    "tau_doc": {
                        **thresholds["tau_doc"],
                        worst_code: min(0.95, round(thresholds["tau_doc"][worst_code] + 0.05, 2)),
                    },
                }
            )
        candidates.append(
            {
                **thresholds,
                "tau_doc": {
                    c: min(0.95, round(thresholds["tau_doc"][c] + 0.05, 2)) for c in CODES
                },
                "tau_seg_floor": min(0.85, round(thresholds["tau_seg_floor"] + 0.05, 2)),
            }
        )

        best_cand_pair: tuple[tuple[int, tuple[Any, ...]], dict[str, Any], dict[str, Any]] | None = None
        for cand in candidates:
            m = _eval_thresholds_on_val(val_items, p_dom, p_doc, p_seg, cand)
            excess = max(0, m["fp_tc1"] - max_fp_tc1) + max(0, m["fp_tc2"] - max_fp_tc2)
            rank = ((-excess, m["rank_key"]), cand, m)
            if best_cand_pair is None or rank[0] > best_cand_pair[0]:
                best_cand_pair = rank
        assert best_cand_pair is not None
        if best_cand_pair[1] == thresholds:
            break
        thresholds, cur_metrics = best_cand_pair[1], best_cand_pair[2]

    # Fallback nếu vẫn vượt trần sau khi nâng cục bộ
    if not _is_valid(cur_metrics):
        for tau_d in (0.60, 0.70, 0.80, 0.85, 0.90, 0.95):
            for tau_c in (0.60, 0.70, 0.80, 0.85, 0.90, 0.95):
                cand = {
                    **thresholds,
                    "tau_domain": max(thresholds["tau_domain"], tau_d),
                    "tau_doc": {c: max(thresholds["tau_doc"][c], tau_c) for c in CODES},
                }
                m = _eval_thresholds_on_val(val_items, p_dom, p_doc, p_seg, cand)
                if _is_valid(m):
                    thresholds, cur_metrics = cand, m
                    break
            if _is_valid(cur_metrics):
                break

    # Giai đoạn B: coordinate ascent tối đa hóa 0.5*Recall + 0.5*Span_F1 trong vùng hợp lệ
    doc_grid = tuple(round(0.15 + 0.05 * step, 2) for step in range(16))
    seg_grid = tuple(round(0.10 + 0.05 * step, 2) for step in range(14))
    dom_grid = tuple(round(0.10 + 0.05 * step, 2) for step in range(17))
    floor_grid = (0.10, 0.15, 0.20, 0.25, 0.30, 0.40)

    for _ in range(2):
        for tau in dom_grid:
            if not _is_dom_valid(tau):
                continue
            cand = {**thresholds, "tau_domain": tau}
            m = _eval_thresholds_on_val(val_items, p_dom, p_doc, p_seg, cand)
            if _is_valid(m) and m["rank_key"] > cur_metrics["rank_key"]:
                thresholds, cur_metrics = cand, m

        for code in CODES:
            for tau in doc_grid:
                cand = {**thresholds, "tau_doc": {**thresholds["tau_doc"], code: tau}}
                m = _eval_thresholds_on_val(val_items, p_dom, p_doc, p_seg, cand)
                if _is_valid(m) and m["rank_key"] > cur_metrics["rank_key"]:
                    thresholds, cur_metrics = cand, m

            for tau_s in seg_grid:
                cand = {**thresholds, "tau_seg": {**thresholds["tau_seg"], code: tau_s}}
                m = _eval_thresholds_on_val(val_items, p_dom, p_doc, p_seg, cand)
                if _is_valid(m) and m["rank_key"] > cur_metrics["rank_key"]:
                    thresholds, cur_metrics = cand, m

        for tau_f in floor_grid:
            cand = {**thresholds, "tau_seg_floor": tau_f}
            m = _eval_thresholds_on_val(val_items, p_dom, p_doc, p_seg, cand)
            if _is_valid(m) and m["rank_key"] > cur_metrics["rank_key"]:
                thresholds, cur_metrics = cand, m

    summary = {
        "fp_tc1": cur_metrics["fp_tc1"],
        "fp_tc2": cur_metrics["fp_tc2"],
        "ood_pass_l1": cur_metrics["ood_pass_l1"],
        "tp": cur_metrics["tp"],
        "fn": cur_metrics["fn"],
        "exact_match": cur_metrics["exact_match"],
        "overall_recall": cur_metrics["overall_recall"],
        "span_f1": cur_metrics["span_f1"],
        "score": round(cur_metrics["score"], 4),
        "n_val": len(val_items),
        "n_ood": len(ood_idx),
        "n_tc2": len(tc2_idx),
        "n_pos": len(pos_idx),
        "fpr_tc1": round(cur_metrics["fp_tc1"] / max(1, len(ood_idx)), 4),
        "fpr_tc2": round(cur_metrics["fp_tc2"] / max(1, len(tc2_idx)), 4),
        "max_fp_tc1": max_fp_tc1,
        "max_fp_tc2": max_fp_tc2,
    }
    return {"thresholds": thresholds, "validation_summary": summary}

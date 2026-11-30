"""Đánh giá Baseline hệ thống cục bộ JobShield v0.9 theo 4 tiêu chí chất lượng sản phẩm."""

from __future__ import annotations

import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parent
REPO_ROOT = SUITE_DIR.parents[2]
AI_DIR = REPO_ROOT / "services" / "ai"
LEGACY_AI_DIR = REPO_ROOT / "tests" / "evaluation" / "_legacy_ai"
MODEL_DIR = REPO_ROOT / "models" / "v3" / "jobshield-phobert-v3-typeA"
VNCORENLP_DIR = REPO_ROOT / "models" / "vncorenlp"
CATALOG_PATH = REPO_ROOT / "backend" / "JobShield.Infrastructure" / "RecruitmentScenarios.json"

sys.path.insert(0, str(AI_DIR))
sys.path.insert(0, str(LEGACY_AI_DIR))

SPEAKER_PREFIXES: tuple[tuple[str, str], ...] = (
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

ABBREVIATIONS: frozenset[str] = frozenset(
    {"tp", "sđt", "sdt", "p", "q", "tx", "tt", "tnhh", "cp", "mr", "ms", "mrs", "dr", "th", "ts", "ths"}
)


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def detect_turn_metadata(line: str) -> tuple[str, str]:
    low = line.lower()
    for prefix, speaker in SPEAKER_PREFIXES:
        if low.startswith(prefix):
            return ("message", speaker)
    return ("unknown", "unknown")


def is_abbreviation_before(line: str, dot_index: int) -> bool:
    token_start = dot_index - 1
    while token_start >= 0 and (line[token_start].isalnum() or line[token_start] == "_"):
        token_start -= 1
    token = line[token_start + 1 : dot_index].lower()
    return len(token) > 0 and token in ABBREVIATIONS


def split_line_into_sentences(line: str) -> list[str]:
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
                and not (ch == "." and punct_end == i + 1 and is_abbreviation_before(line, i))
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


def local_split_and_prepare(original_text: str) -> list[dict]:
    """Tái lập chính xác LocalSentenceSplitter.cs + SentencePreparation.cs với UTF-16 offsets."""
    if not original_text or not original_text.strip():
        return []
    raw_sentences: list[tuple[str, str, str]] = []
    for raw_line in original_text.replace("\r\n", "\n").split("\n"):
        trimmed = raw_line.strip()
        if not trimmed:
            continue
        s_type, speaker = detect_turn_metadata(trimmed)
        for sent in split_line_into_sentences(trimmed):
            raw_sentences.append((sent, s_type, speaker))

    prepared: list[dict] = []
    pos = 0
    u16_pos = 0
    n = len(original_text)
    for idx, (s_text, s_type, speaker) in enumerate(raw_sentences, 1):
        s_trimmed = s_text.strip()
        while pos < n and original_text[pos].isspace():
            u16_pos += utf16_len(original_text[pos])
            pos += 1
        if not original_text[pos:].startswith(s_trimmed):
            raise ValueError(f"Offset mismatch at pos={pos} for {s_trimmed!r}")
        start_u16 = u16_pos
        end_u16 = start_u16 + utf16_len(s_trimmed)
        pos += len(s_trimmed)
        u16_pos = end_u16
        prepared.append(
            {
                "id": f"c{idx}",
                "text": s_trimmed,
                "type": s_type,
                "speaker": speaker,
                "start": start_u16,
                "end": end_u16,
            }
        )
    if original_text[pos:].strip():
        raise ValueError("Trailing non-whitespace after SentencePreparation")
    return prepared


def verify_splitter_parity() -> None:
    """Kiểm chứng khớp 100% với LocalSentenceSplitterTests.cs."""
    t1 = (
        "Địa điểm làm việc: văn phòng TP.HCM. Lương 500.000đ/ngày!\r\n"
        "Gửi CV về hr@anphat.vn hoặc xem tại https://tuyen-dung.example.vn để biết chi tiết? Xin cảm ơn."
    )
    p1 = local_split_and_prepare(t1)
    assert [s["text"] for s in p1] == [
        "Địa điểm làm việc: văn phòng TP.HCM.",
        "Lương 500.000đ/ngày!",
        "Gửi CV về hr@anphat.vn hoặc xem tại https://tuyen-dung.example.vn để biết chi tiết?",
        "Xin cảm ơn.",
    ]
    assert all(s["type"] == "unknown" and s["speaker"] == "unknown" for s in p1)

    t2 = (
        "HR: Em cần đóng phí hồ sơ 500.000đ. Chuyển trước 17h nhé!\n"
        "Ứng viên: Dạ phí này có hoàn lại không ạ?\n"
        "Quản lý: Hoàn lại sau khi nhận việc."
    )
    p2 = local_split_and_prepare(t2)
    assert [(s["type"], s["speaker"]) for s in p2] == [
        ("message", "recruiter"),
        ("message", "recruiter"),
        ("message", "applicant"),
        ("message", "recruiter"),
    ]


def span_char_set(spans: list[dict]) -> set[int]:
    chars: set[int] = set()
    for sp in spans:
        chars.update(range(sp["start"], sp["end"]))
    return chars


def main() -> None:
    verify_splitter_parity()

    if not os.environ.get("JAVA_HOME"):
        default_jdk = Path("C:/Program Files/Microsoft/jdk-21.0.13.21-hotspot")
        if default_jdk.exists():
            os.environ["JAVA_HOME"] = str(default_jdk)

    from phobert_v3_inference import PhoBertV3TypeAClassifier

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    explanations = catalog["explanations"]

    t0 = time.perf_counter()
    classifier = PhoBertV3TypeAClassifier(model_dir=MODEL_DIR, segmenter_dir=VNCORENLP_DIR)
    load_sec = time.perf_counter() - t0

    cases = [
        json.loads(l)
        for l in (SUITE_DIR / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    prov = {
        json.loads(l)["sample_id"]: json.loads(l)
        for l in (SUITE_DIR / "provenance.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    }

    results: list[dict] = []
    latencies_ms: list[float] = []

    for c in cases:
        raw_text = c["raw_text"]
        sents = local_split_and_prepare(raw_text)
        ai_input = [
            {"id": s["id"], "type": s["type"], "speaker": s["speaker"], "text": s["text"]}
            for s in sents
        ]
        s_t0 = time.perf_counter()
        pred = classifier.predict(ai_input)
        lat_ms = (time.perf_counter() - s_t0) * 1000.0
        latencies_ms.append(lat_ms)

        sent_by_id = {s["id"]: s for s in sents}
        pred_codes = sorted({f["code"] for f in pred["findings"]})
        pred_ev_ids = sorted({sid for f in pred["findings"] for sid in f["evidence_sentence_ids"]})
        pred_spans = [
            {
                "code": f["code"],
                "start": sent_by_id[sid]["start"],
                "end": sent_by_id[sid]["end"],
                "text": sent_by_id[sid]["text"],
            }
            for f in pred["findings"]
            for sid in f["evidence_sentence_ids"]
        ]

        # Kiểm tra bước tách câu có cắt ngang một expected_evidence_span nào không
        split_cut_inside = False
        for esp in c["expected_evidence_spans"]:
            for s in sents:
                if esp["start"] < s["end"] < esp["end"]:
                    split_cut_inside = True

        # Tính highlight overlap theo UTF-16 char
        exp_chars = span_char_set(c["expected_evidence_spans"])
        pred_chars = span_char_set(pred_spans)
        inter = len(exp_chars & pred_chars)
        sp_prec = inter / len(pred_chars) if pred_chars else (1.0 if not exp_chars else 0.0)
        sp_rec = inter / len(exp_chars) if exp_chars else 1.0
        sp_f1 = (2 * inter / (len(exp_chars) + len(pred_chars))) if (exp_chars or pred_chars) else 1.0
        spillover = (len(pred_chars - exp_chars) / len(pred_chars)) if pred_chars else 0.0

        results.append(
            {
                "sample_id": c["sample_id"],
                "category": c["category"],
                "origin": prov[c["sample_id"]]["origin"],
                "watch_only": c["watch_only"],
                "expected_label": c["expected_label"],
                "expected_codes": c["expected_codes"],
                "predicted_label": pred["label"],
                "predicted_codes": pred_codes,
                "predicted_evidence_ids": pred_ev_ids,
                "predicted_explanations": {code: explanations.get(code, "") for code in pred_codes},
                "sentence_count": len(sents),
                "split_cut_inside_span": split_cut_inside,
                "span_precision": round(sp_prec, 4),
                "span_recall": round(sp_rec, 4),
                "span_f1": round(sp_f1, 4),
                "spillover_rate": round(spillover, 4),
                "inter_chars": inter,
                "exp_chars": len(exp_chars),
                "pred_chars": len(pred_chars),
                "latency_ms": round(lat_ms, 2),
                "label_correct": pred["label"] == c["expected_label"],
                "exact_codes": pred_codes == sorted(c["expected_codes"]),
                "core_problem_covered": bool(set(pred_codes) & set(c["expected_codes"])),
                "has_spurious_code": bool(set(pred_codes) - set(c["expected_codes"])),
                "notes": c["notes"],
                "raw_text": raw_text,
            }
        )

    # Tổng hợp chỉ số 4 tiêu chí
    def by_cat(cat: str) -> list[dict]:
        return [r for r in results if r["category"] == cat]

    tc1 = by_cat("TC1_non_recruitment")
    tc1_watch = by_cat("TC1_non_recruitment_scam_watch")
    tc2 = by_cat("TC2_normal_recruitment")
    tc3a = by_cat("TC3A_explicit_scam")
    tc3b = by_cat("TC3B_subtle_scam")
    tc3_all = tc3a + tc3b

    tc1_fp = sum(1 for r in tc1 if r["predicted_label"] == "suspicious")
    tc2_fp = sum(1 for r in tc2 if r["predicted_label"] == "suspicious")
    tc3a_tp = sum(1 for r in tc3a if r["predicted_label"] == "suspicious")
    tc3b_tp = sum(1 for r in tc3b if r["predicted_label"] == "suspicious")

    # TC4 metrics on tc3_all
    total_inter = sum(r["inter_chars"] for r in tc3_all)
    total_exp = sum(r["exp_chars"] for r in tc3_all)
    total_pred = sum(r["pred_chars"] for r in tc3_all)
    micro_sp_p = total_inter / total_pred if total_pred else 0.0
    micro_sp_r = total_inter / total_exp if total_exp else 0.0
    micro_sp_f1 = (2 * total_inter / (total_exp + total_pred)) if (total_exp + total_pred) else 0.0
    micro_spillover = ((total_pred - total_inter) / total_pred) if total_pred else 0.0

    exact_code_cnt = sum(1 for r in tc3_all if r["exact_codes"])
    core_cov_cnt = sum(1 for r in tc3_all if r["core_problem_covered"])
    spurious_cnt = sum(1 for r in tc3_all if r["has_spurious_code"])
    split_cut_cnt = sum(1 for r in tc3_all if r["split_cut_inside_span"])

    # Per-code recall across TC3A + TC3B
    code_stats = {}
    for code in ("G01", "G02", "G03", "G04", "G05", "G06", "G07", "G08"):
        sub = [r for r in tc3_all if code in r["expected_codes"]]
        det_label = sum(1 for r in sub if r["predicted_label"] == "suspicious")
        det_code = sum(1 for r in sub if code in r["predicted_codes"])
        code_stats[code] = {
            "total": len(sub),
            "detected_suspicious": det_label,
            "detected_exact_code": det_code,
            "label_recall": round(det_label / max(1, len(sub)), 4),
            "code_recall": round(det_code / max(1, len(sub)), 4),
        }

    lat_sorted = sorted(latencies_ms)
    summary = {
        "model": classifier.model_name,
        "load_seconds": round(load_sec, 2),
        "total_samples": len(results),
        "latency_p50_ms": round(lat_sorted[len(lat_sorted) // 2], 2),
        "latency_p95_ms": round(lat_sorted[int(0.95 * len(lat_sorted))], 2),
        "TC1_non_recruitment": {
            "total": len(tc1),
            "pass_not_detected": len(tc1) - tc1_fp,
            "false_alarms": tc1_fp,
            "fpr": round(tc1_fp / len(tc1), 4),
        },
        "TC1_watch_non_recruitment_scam": {
            "total": len(tc1_watch),
            "suspicious": sum(1 for r in tc1_watch if r["predicted_label"] == "suspicious"),
            "not_detected": sum(1 for r in tc1_watch if r["predicted_label"] == "not_detected"),
        },
        "TC2_normal_recruitment": {
            "total": len(tc2),
            "pass_not_detected": len(tc2) - tc2_fp,
            "false_alarms": tc2_fp,
            "fpr": round(tc2_fp / len(tc2), 4),
        },
        "TC3A_explicit_scam": {
            "total": len(tc3a),
            "detected": tc3a_tp,
            "missed": len(tc3a) - tc3a_tp,
            "recall": round(tc3a_tp / len(tc3a), 4),
        },
        "TC3B_subtle_scam": {
            "total": len(tc3b),
            "detected": tc3b_tp,
            "missed": len(tc3b) - tc3b_tp,
            "recall": round(tc3b_tp / len(tc3b), 4),
        },
        "TC4_split_highlight_explain": {
            "total_positive": len(tc3_all),
            "split_cut_inside_span": split_cut_cnt,
            "highlight_micro_precision": round(micro_sp_p, 4),
            "highlight_micro_recall": round(micro_sp_r, 4),
            "highlight_micro_f1": round(micro_sp_f1, 4),
            "clean_spillover_rate": round(micro_spillover, 4),
            "exact_explanation_match": exact_code_cnt,
            "exact_explanation_rate": round(exact_code_cnt / len(tc3_all), 4),
            "core_problem_covered": core_cov_cnt,
            "core_problem_covered_rate": round(core_cov_cnt / len(tc3_all), 4),
            "spurious_explanation_cases": spurious_cnt,
            "spurious_explanation_rate": round(spurious_cnt / len(tc3_all), 4),
        },
        "per_code_recall": code_stats,
    }

    (SUITE_DIR / "baseline_results.json").write_text(
        json.dumps({"summary": summary, "results": results}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # Xuất BASELINE_REPORT.md
    md = [
        "# Báo cáo Baseline Hệ thống Cục bộ `v0.9` trên `product-quality-v1` (150 mẫu)",
        "",
        f"**Pipeline đo:** `LocalSentenceSplitter` (không Groq) → `{classifier.model_name}` (`tau_gate={classifier.tau_gate}`) → `RecruitmentScenarios.json`",
        f"**Hiệu năng CPU:** Cold load `{load_sec:.2f}s` · Latency `p50 = {summary['latency_p50_ms']} ms` · `p95 = {summary['latency_p95_ms']} ms`",
        "",
        "## 1. Tổng hợp theo 4 Tiêu chí Chất lượng Sản phẩm",
        "",
        "| Tiêu chí | Số mẫu | Kết quả Baseline `v0.9` | Mục tiêu đề xuất cho `v4` |",
        "|---|---:|---|---|",
        f"| **TC1. Ngoài miền tuyển dụng (OOD sạch) → `not_detected`** | {len(tc1)} | Đúng **{len(tc1)-tc1_fp}/{len(tc1)}** · Báo nhầm **{tc1_fp}** (`FPR = {100*tc1_fp/len(tc1):.1f}%`) | `FPR ≤ 5%` |",
        f"| **TC2. Câu/tin bình thường trong tuyển dụng → `not_detected`** | {len(tc2)} | Đúng **{len(tc2)-tc2_fp}/{len(tc2)}** · Báo nhầm **{tc2_fp}** (`FPR = {100*tc2_fp/len(tc2):.1f}%`) | `FPR ≤ 5%` |",
        f"| **TC3A. Lừa đảo rõ ràng → `suspicious`** | {len(tc3a)} | Phát hiện **{tc3a_tp}/{len(tc3a)}** · Sót **{len(tc3a)-tc3a_tp}** (`Recall = {100*tc3a_tp/len(tc3a):.1f}%`) | `Recall ≥ 92%` |",
        f"| **TC3B. Lừa đảo ẩn ý / liên kết / teencode → `suspicious`** | {len(tc3b)} | Phát hiện **{tc3b_tp}/{len(tc3b)}** · Sót **{len(tc3b)-tc3b_tp}** (`Recall = {100*tc3b_tp/len(tc3b):.1f}%`) | `Recall ≥ 85%` |",
        f"| **TC4a. Tách câu sạch (không cắt ngang span bằng chứng)** | {len(tc3_all)} | Cắt ngang span: **{split_cut_cnt}/{len(tc3_all)}** ca | `0` ca cắt ngang |",
        f"| **TC4b. Tô sáng đúng câu có vấn đề (UTF-16 Span F1)** | {len(tc3_all)} | Precision `{micro_sp_p:.3f}` · Recall `{micro_sp_r:.3f}` · **F1 `{micro_sp_f1:.3f}`** · Tràn câu sạch `{100*micro_spillover:.1f}%` | `Span F1 ≥ 0.75` |",
        f"| **TC4c. Giải thích đúng vấn đề (`G01`–`G08`)** | {len(tc3_all)} | Khớp đúng 100% mã: **{exact_code_cnt}/{len(tc3_all)}** (`{100*exact_code_cnt/len(tc3_all):.1f}%`) · Đúng mã lõi: **{core_cov_cnt}/{len(tc3_all)}** (`{100*core_cov_cnt/len(tc3_all):.1f}%`) · Gắn dư mã sai: **{spurious_cnt}/{len(tc3_all)}** (`{100*spurious_cnt/len(tc3_all):.1f}%`) | Exact `≥ 75%`, Tràn mã `≤ 10%` |",
        "",
        f"> Theo dõi riêng (`TC1_watch` — 10 ca lừa đảo ngoài tuyển dụng): `{summary['TC1_watch_non_recruitment_scam']['suspicious']}/10` trả `suspicious`, `{summary['TC1_watch_non_recruitment_scam']['not_detected']}/10` trả `not_detected`.",
        "",
        "## 2. Recall theo từng nhóm hành vi `G01`–`G08` (TC3A + TC3B)",
        "",
        "| Mã | Tổng ca | Phát hiện `suspicious` | Gán đúng mã | `Label Recall` | `Code Recall` |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for code, st in code_stats.items():
        md.append(
            f"| `{code}` | {st['total']} | {st['detected_suspicious']} | {st['detected_exact_code']} | {100*st['label_recall']:.1f}% | {100*st['code_recall']:.1f}% |"
        )

    md.extend(["", "## 3. Các ca lỗi tiêu biểu cần xử lý ở Chặng 2 (Research PA3 + Data v4)", ""])
    md.append("### A. Báo nhầm trên TC1 (Ngoài miền tuyển dụng)")
    for r in tc1:
        if r["predicted_label"] == "suspicious":
            md.append(f"- `{r['sample_id']}` (`{r['origin']}` → `{r['predicted_codes']}`): {r['notes']}")
    md.append("")
    md.append("### B. Báo nhầm trên TC2 (Câu/tin bình thường trong tuyển dụng)")
    for r in tc2:
        if r["predicted_label"] == "suspicious":
            md.append(f"- `{r['sample_id']}` (`{r['predicted_codes']}`): {r['notes']}")
    md.append("")
    md.append("### C. Bỏ sót trên TC3A & TC3B (Lừa đảo rõ & ẩn ý)")
    for r in tc3_all:
        if r["predicted_label"] == "not_detected":
            md.append(f"- `{r['sample_id']}` (`{r['category']}`, kỳ vọng `{r['expected_codes']}`): {r['notes']}")

    (SUITE_DIR / "BASELINE_REPORT.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

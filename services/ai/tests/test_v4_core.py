"""Kiểm thử 4 seam công khai cho Lõi AI JobShield v4 (không chạm test.jsonl)."""

from __future__ import annotations

import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
import torch.nn as nn
from transformers import AutoTokenizer, RobertaConfig, RobertaModel

from modeling_v4 import (
    JobShieldV4Classifier,
    JobShieldV4Model,
    compute_v4_loss,
    quantize_fp16_roundtrip_,
    save_v4_checkpoint,
)
from preprocessing_v4 import (
    CODES,
    apply_temperature_scaling,
    decode_v4_predictions,
    encode_document_windows,
    extract_v4_targets,
    fit_temperature_scaling,
    maybe_augment_segment_texts,
    optimize_v4_thresholds,
)
from segment_splitter_v2 import align_segments_to_raw_text, split_segments_v2

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_ROOT = REPO_ROOT.parent


class _DummyTokenizer:
    cls_token_id = 0
    sep_token_id = 2
    pad_token_id = 1
    unk_token_id = 3

    def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
        ids = [10 + (abs(hash(tok)) % 190) for tok in text.split()]
        return self.build_inputs_with_special_tokens(ids) if add_special_tokens else ids

    def build_inputs_with_special_tokens(self, token_ids: list[int]) -> list[int]:
        return [self.cls_token_id, *token_ids, self.sep_token_id]


class _TinyEncoder(nn.Module):
    def __init__(self, vocab_size: int = 256, hidden_size: int = 32) -> None:
        super().__init__()
        self.config = SimpleNamespace(hidden_size=hidden_size)
        self.register_buffer("position_ids", torch.arange(512, dtype=torch.long))
        self.emb = nn.Embedding(vocab_size, hidden_size)
        self.proj = nn.Linear(hidden_size, hidden_size)

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> SimpleNamespace:
        x = torch.tanh(self.proj(self.emb(input_ids))) * attention_mask.unsqueeze(-1).float()
        return SimpleNamespace(last_hidden_state=x)


# =====================================================================
# SEAM 1: segment_splitter_v2 & splitter_parity_cases.json
# =====================================================================

def test_seam1_splitter_parity_cases_and_utf16_alignment() -> None:
    parity_path = REPO_ROOT / "tests" / "evaluation" / "splitter_parity_cases.json"
    data = json.loads(parity_path.read_text(encoding="utf-8"))
    assert len(data["cases"]) == 12

    for case in data["cases"]:
        raw = case["raw_text"]
        segs = split_segments_v2(raw)
        assert segs == case["expected_segments"], f"Lệch ca {case['case_id']}"
        raw_u16 = raw.encode("utf-16-le")
        for s in segs:
            assert raw[s["start"] : s["end"]] == s["text"]
            assert raw_u16[s["utf16_start"] * 2 : s["utf16_end"] * 2].decode("utf-16-le") == s["text"]

        if segs:
            resolved_raw, aligned = align_segments_to_raw_text(raw, segs)
            assert resolved_raw == raw
            assert aligned == segs

    # Kiểm tra chế độ chỉ truyền sentences (tương thích ngược) & chặn lỗi đầu vào
    _, fallback = align_segments_to_raw_text(
        raw_text=None,
        sentences=[{"id": "c1", "text": "Tuyển CTV."}, {"id": "c2", "text": "Không thu phí."}],
    )
    assert [s["line_index"] for s in fallback] == [0, 1]

    with pytest.raises(ValueError):
        align_segments_to_raw_text("abc", [{"id": "c1", "text": "xyz"}])
    with pytest.raises(ValueError):
        align_segments_to_raw_text("a b", [{"id": "c1", "text": "a"}, {"id": "c1", "text": "b"}])
    with pytest.raises(ValueError):
        split_segments_v2("Xin chào\x00ẩn")


# =====================================================================
# SEAM 2: encode_document_windows, extract_v4_targets & augmentation
# =====================================================================

def test_seam2_sliding_windows_cover_all_tokens_and_sep_on_newline() -> None:
    tok = _DummyTokenizer()
    # 1 đoạn dài > 2.600 ký tự (1 câu đơn > 550 token) + 1 câu dòng mới
    long_text = " ".join(f"w{i}" for i in range(550)) + "\n" + " ".join(f"v{j}" for j in range(30))
    assert len(long_text) > 2600
    segs = split_segments_v2(long_text)
    assert len(segs) == 2

    for max_len in (256, 512):
        enc = encode_document_windows(segs, tok, max_length=max_len)
        assert enc["total_tokens"] == 550 + 1 + 30  # có 1 sep_token_id ở chỗ \n
        assert enc["seg_token_spans"][0] == (0, 550)
        assert enc["seg_token_spans"][1] == (551, 581)
        covered = set()
        for w in enc["windows"]:
            assert len(w["input_ids"]) <= max_len
            covered.update(range(w["doc_start"], w["doc_end"]))
        assert covered == set(range(enc["total_tokens"]))

    # Cùng dòng không chèn sep_token_id
    same_line_segs = split_segments_v2("Lương 10tr; đóng trước 300k.")
    enc_same = encode_document_windows(same_line_segs, tok, max_length=256)
    assert enc_same["seg_token_spans"][0][1] == enc_same["seg_token_spans"][1][0]


def test_seam2_extract_targets_on_real_validation_and_augmentation() -> None:
    val_path = WORKSPACE_ROOT / "data" / "v4" / "validation.jsonl"
    if not val_path.exists():
        pytest.skip("Thiếu data/v4/validation.jsonl")

    val_rows = [json.loads(line) for line in val_path.read_text(encoding="utf-8").splitlines()]
    assert len(val_rows) == 142

    for row in val_rows:
        segs = split_segments_v2(row["raw_text"])
        tgt = extract_v4_targets(row, segs)
        if row["domain_label"] == "ood":
            assert tgt["y_domain"] == 0.0
            assert sum(tgt["y_doc"]) == 0.0
        else:
            assert tgt["y_domain"] == 1.0
            for sp in row["evidence_spans"]:
                c_idx = CODES.index(sp["code"])
                assert tgt["y_doc"][c_idx] == 1.0
                assert any(row_seg[c_idx] == 1.0 for row_seg in tgt["y_seg"])

    orig = ["Em không cần chuyển khoản 300.000đ đâu nhé."]
    assert maybe_augment_segment_texts(orig, random.Random(1), enable=False) == orig
    aug = maybe_augment_segment_texts(orig, random.Random(2), enable=True, aug_prob=1.0)
    assert len(aug) == 1 and aug[0].strip() != ""


# =====================================================================
# SEAM 3: JobShieldV4Model, compute_v4_loss & fp16 roundtrip save/load
# =====================================================================

def test_seam3_model_forward_ood_mask_and_gradients() -> None:
    torch.manual_seed(42)
    tok = _DummyTokenizer()
    enc = _TinyEncoder(vocab_size=256, hidden_size=32)
    model = JobShieldV4Model(enc, num_codes=len(CODES), dropout=0.0)

    # Batch gồm: 1 bài dài nhiều cửa sổ (recruitment dương), 1 TC2 sạch, 1 ood
    doc_pos = {
        "raw_text": " ".join(f"p{i}" for i in range(300)) + "\nĐóng cọc 300k.",
        "domain_label": "recruitment",
        "evidence_spans": [],
    }
    segs_pos = split_segments_v2(doc_pos["raw_text"])
    doc_pos["evidence_spans"] = [
        {"code": "G01", "start": segs_pos[1]["start"], "end": segs_pos[1]["end"], "text": segs_pos[1]["text"]}
    ]
    doc_tc2 = {"raw_text": "Phỏng vấn trực tiếp, không thu phí.", "domain_label": "recruitment", "evidence_spans": []}
    doc_ood = {"raw_text": "Chuyển cọc phòng trọ 2 triệu.", "domain_label": "ood", "evidence_spans": []}

    rows = [doc_pos, doc_tc2, doc_ood]
    encoded_docs = [encode_document_windows(split_segments_v2(r["raw_text"]), tok, max_length=256) for r in rows]
    targets = [extract_v4_targets(r, split_segments_v2(r["raw_text"])) for r in rows]

    out = model.forward_documents(encoded_docs, pad_token_id=tok.pad_token_id, device=torch.device("cpu"))
    assert out["domain_logits"].shape == (3,)
    assert out["doc_logits"].shape == (3, 8)
    assert out["seg_logits_list"][0].shape == (2, 8)

    loss, stats = compute_v4_loss(out, targets)
    assert torch.isfinite(loss)
    assert stats["loss_seg"] > 0.0
    loss.backward()
    for name, p in model.named_parameters():
        if p.requires_grad and p.grad is not None:
            assert torch.isfinite(p.grad).all(), f"Non-finite grad at {name}"

    # Batch thuần ood -> Tầng 3 phải bị mask hoàn toàn (= 0.0)
    model.zero_grad(set_to_none=True)
    out_ood = model.forward_documents([encoded_docs[2]], pad_token_id=tok.pad_token_id, device=torch.device("cpu"))
    loss_ood, stats_ood = compute_v4_loss(out_ood, [targets[2]])
    assert stats_ood["loss_seg"] == 0.0
    loss_ood.backward()
    for p in model.seg_head.parameters():
        assert p.grad is None or torch.all(p.grad == 0)

    # quantize_fp16_roundtrip_ không làm hỏng buffer int64
    quantize_fp16_roundtrip_(model)
    assert enc.position_ids.dtype == torch.long


def test_seam3_safetensors_fp16_checkpoint_reload_parity(tmp_path: Path) -> None:
    v4_tok = REPO_ROOT / "models" / "v4" / "jobshield-xlmr-v4" / "checkpoint"
    v3_tok = REPO_ROOT / "models" / "v3" / "jobshield-phobert-v3-typeA" / "checkpoint"
    tok_dir = v4_tok if v4_tok.exists() else v3_tok
    if not tok_dir.exists():
        pytest.skip("Thiếu tokenizer cục bộ để test save/load safetensors.")

    tok = AutoTokenizer.from_pretrained(tok_dir, local_files_only=True)
    cfg = RobertaConfig(
        vocab_size=tok.vocab_size,
        hidden_size=32,
        num_hidden_layers=1,
        num_attention_heads=4,
        intermediate_size=64,
        max_position_embeddings=258,
        type_vocab_size=1,
        pad_token_id=tok.pad_token_id or 1,
    )
    mini_enc = RobertaModel(cfg)
    model = JobShieldV4Model(mini_enc, num_codes=len(CODES), dropout=0.0)
    model.eval()
    quantize_fp16_roundtrip_(model)

    thresholds = {
        "temperatures": {"domain": 1.0, "doc": 1.0, "seg": 1.0},
        "tau_domain": 0.5,
        "tau_doc": {c: 0.5 for c in CODES},
        "tau_seg": {c: 0.3 for c in CODES},
        "tau_seg_floor": 0.2,
    }
    meta = {
        "model_name": "mini-v4-test",
        "max_length": 64,
        "requires_word_segmenter": False,
        "codes": list(CODES),
    }
    save_dir = tmp_path / "mini-v4"
    save_v4_checkpoint(model, tok, save_dir, meta, thresholds)

    sample_text = "HR: Tuyển CTV nhập liệu.\nHR: Đóng cọc 300k."
    segs = split_segments_v2(sample_text)
    enc_doc = encode_document_windows(segs, tok, max_length=64)
    with torch.no_grad():
        orig_out = model.forward_documents([enc_doc], pad_token_id=tok.pad_token_id or 1, device=torch.device("cpu"))

    clf = JobShieldV4Classifier(save_dir)
    re_out = clf.predict_logits(raw_text=sample_text)
    assert abs(float(orig_out["domain_logits"][0].item()) - re_out["domain_logit"]) < 1e-4
    assert torch.allclose(orig_out["doc_logits"][0], torch.tensor(re_out["doc_logits"]), atol=1e-4)
    assert torch.allclose(orig_out["seg_logits_list"][0], torch.tensor(re_out["seg_logits"]), atol=1e-4)

    # Kiểm tra truyền sẵn mock segmenter khi requires_word_segmenter=True mà không cần JVM
    wseg_dir = tmp_path / "mini-v4-wseg"
    save_v4_checkpoint(model, tok, wseg_dir, {**meta, "requires_word_segmenter": True}, thresholds)
    mock_seg = SimpleNamespace(word_segment=lambda s: s.split())
    clf_wseg = JobShieldV4Classifier(wseg_dir, segmenter=mock_seg)
    pred_wseg = clf_wseg.predict(raw_text=sample_text)
    assert pred_wseg["label"] in {"suspicious", "not_detected"}


# =====================================================================
# SEAM 4: decode_v4_predictions & optimize_v4_thresholds (FPR <= 5%)
# =====================================================================

def test_seam4_decode_invariants_and_compact_code_rules() -> None:
    thresholds = {
        "tau_domain": 0.5,
        "tau_doc": {c: 0.5 for c in CODES},
        "tau_seg": {c: 0.4 for c in CODES},
        "tau_seg_floor": 0.25,
    }

    # 1. Tầng 1 chặn -> not_detected
    assert decode_v4_predictions(0.49, [0.99] * 8, [[0.99] * 8], ["c1"], thresholds) == {
        "label": "not_detected",
        "findings": [],
    }

    # 2. Tầng 2 qua nhưng Tầng 3 dưới floor -> hủy mã để giữ bất biến 0% 502
    out_floor = decode_v4_predictions(0.9, [0.8, 0, 0, 0, 0, 0, 0, 0], [[0.2] + [0.0] * 7], ["c1"], thresholds)
    assert out_floor == {"label": "not_detected", "findings": []}

    # 3. Cấm G08 đè G01-G07 trên cùng 1 câu; giữ tối đa 2 mã nếu cùng >= 0.80 & lệch <= 0.10
    p_doc = [0.95, 0.95, 0.95, 0.1, 0.1, 0.1, 0.1, 0.99]
    p_seg = [
        # c1: G01=0.90, G02=0.88 (giữ cả 2), G03=0.87 (bỏ mã 3), G08=0.99 (bị loại)
        [0.90, 0.88, 0.87, 0.0, 0.0, 0.0, 0.0, 0.99],
        # c2: chỉ G08=0.95 -> giữ G08
        [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.95],
    ]
    out_compact = decode_v4_predictions(0.95, p_doc, p_seg, ["c1", "c2"], thresholds)
    assert out_compact == {
        "label": "suspicious",
        "findings": [
            {"code": "G01", "evidence_sentence_ids": ["c1"]},
            {"code": "G02", "evidence_sentence_ids": ["c1"]},
            {"code": "G08", "evidence_sentence_ids": ["c2"]},
        ],
    }


def test_seam4_optimize_thresholds_enforces_5pct_fpr_cap() -> None:
    val_rows: list[dict] = []
    dom_logits: list[float] = []
    doc_logits: list[list[float]] = []
    seg_logits: list[list[list[float]]] = []

    for i in range(50):
        val_rows.append(
            {
                "sample_id": f"OOD-{i}",
                "domain_label": "ood",
                "overall_label": "not_detected",
                "raw_text": f"Chuyển cọc trọ {i}.",
                "evidence_spans": [],
            }
        )
        dom_logits.append(-2.0 if i < 48 else 0.5)  # 2 ca ood nhiễu lọt cao
        doc_logits.append([-2.5] * 8)
        seg_logits.append([[-2.5] * 8])

    for i in range(51):
        val_rows.append(
            {
                "sample_id": f"TC2-{i}",
                "domain_label": "recruitment",
                "overall_label": "not_detected",
                "raw_text": f"Tuyển nhân viên {i}.",
                "evidence_spans": [],
            }
        )
        dom_logits.append(2.5)
        doc_logits.append([0.6 if i < 3 else -2.5] + [-2.5] * 7)  # 3 ca TC2 nhiễu
        seg_logits.append([[0.5 if i < 3 else -2.5] + [-2.5] * 7])

    for i in range(41):
        txt = f"Đóng cọc 300k {i}."
        val_rows.append(
            {
                "sample_id": f"POS-{i}",
                "domain_label": "recruitment",
                "overall_label": "suspicious",
                "raw_text": txt,
                "evidence_spans": [{"code": "G01", "start": 0, "end": len(txt), "text": txt}],
            }
        )
        dom_logits.append(3.0)
        doc_logits.append([3.0] + [-3.0] * 7)
        seg_logits.append([[3.0] + [-3.0] * 7])

    temps = fit_temperature_scaling(val_rows, dom_logits, doc_logits, seg_logits)
    p_dom, p_doc, p_seg = apply_temperature_scaling(dom_logits, doc_logits, seg_logits, temps)
    tuned = optimize_v4_thresholds(val_rows, p_dom, p_doc, p_seg, temperatures=temps, max_fpr=0.05)

    summary = tuned["validation_summary"]
    assert summary["fpr_tc1"] <= 0.05
    assert summary["fpr_tc2"] <= 0.05
    assert summary["fp_tc1"] <= 2
    assert summary["fp_tc2"] <= 2
    assert summary["overall_recall"] >= 0.95

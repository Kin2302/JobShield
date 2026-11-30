"""Kiến trúc Neural 3 tầng JobShield v4: Span Pooling + Cross-Segment Gated + Attention MIL."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from contextlib import chdir
from pathlib import Path
from threading import Lock
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F
from transformers import AutoConfig, AutoModel, AutoTokenizer

from preprocessing_v4 import (
    CODES,
    apply_temperature_scaling,
    decode_v4_predictions,
    encode_document_windows,
)
from segment_splitter_v2 import align_segments_to_raw_text


class SelfAttentiveSpanPooler(nn.Module):
    """Gom token trong ranh giới riêng [tok_s, tok_e) thành biểu diễn câu s_init."""

    def __init__(self, hidden_size: int, dropout: float = 0.1) -> None:
        super().__init__()
        self.scorer = nn.Sequential(
            nn.Dropout(dropout),
            nn.Linear(hidden_size, 1),
        )

    def forward(
        self, h_doc: torch.Tensor, seg_token_spans: Sequence[tuple[int, int]]
    ) -> torch.Tensor:
        token_scores = self.scorer(h_doc).squeeze(-1)  # (L,)
        pooled: list[torch.Tensor] = []
        for tok_s, tok_e in seg_token_spans:
            if tok_e <= tok_s:
                pooled.append(torch.zeros(h_doc.size(-1), device=h_doc.device, dtype=h_doc.dtype))
                continue
            weights = torch.softmax(token_scores[tok_s:tok_e].float(), dim=0).to(h_doc.dtype)
            pooled.append(torch.sum(weights.unsqueeze(-1) * h_doc[tok_s:tok_e], dim=0))
        return torch.stack(pooled, dim=0)  # (S, H)


class CrossSegmentGatedEncoder(nn.Module):
    """1 lớp Cross-Segment Attention + Gated Residual (b_g = -2.0 ưu tiên ý gốc)."""

    def __init__(
        self,
        hidden_size: int,
        nhead: int = 8,
        dropout: float = 0.1,
        init_gate_bias: float = -2.0,
    ) -> None:
        super().__init__()
        self.layer = nn.TransformerEncoderLayer(
            d_model=hidden_size,
            nhead=nhead,
            dim_feedforward=hidden_size * 2,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.gate_proj = nn.Linear(hidden_size * 2, hidden_size)
        nn.init.constant_(self.gate_proj.bias, init_gate_bias)
        self.norm = nn.LayerNorm(hidden_size)

    def forward(self, s_init: torch.Tensor) -> torch.Tensor:
        ctx = self.layer(s_init.unsqueeze(0)).squeeze(0)  # (S, H)
        gate = torch.sigmoid(self.gate_proj(torch.cat([s_init, ctx], dim=-1)))
        return self.norm(s_init + gate * (ctx - s_init))


class AttentionMILPooler(nn.Module):
    """Gom biểu diễn các câu trong bài theo độ đáng chú ý riêng cho từng đầu ra."""

    def __init__(self, hidden_size: int, num_queries: int) -> None:
        super().__init__()
        self.queries = nn.Parameter(torch.randn(num_queries, hidden_size) * 0.02)
        self.scale = 1.0 / math.sqrt(hidden_size)

    def forward(self, s_ctx: torch.Tensor) -> torch.Tensor:
        attn_logits = torch.matmul(self.queries, s_ctx.transpose(0, 1)) * self.scale  # (Q, S)
        attn = torch.softmax(attn_logits.float(), dim=-1).to(s_ctx.dtype)
        return torch.matmul(attn, s_ctx)  # (Q, H)


class JobShieldV4Model(nn.Module):
    """Mô hình 3 tầng dùng chung cho PhoBERT / XLM-R / mDeBERTa-v3."""

    def __init__(
        self,
        encoder_or_name: nn.Module | str | Path,
        num_codes: int = 8,
        dropout: float = 0.1,
        local_files_only: bool = False,
        gradient_checkpointing: bool = False,
        from_config_only: bool = False,
    ) -> None:
        super().__init__()
        if isinstance(encoder_or_name, nn.Module):
            self.encoder = encoder_or_name
            hidden_size = int(self.encoder.config.hidden_size)
        elif from_config_only:
            cfg = AutoConfig.from_pretrained(encoder_or_name, local_files_only=local_files_only)
            self.encoder = AutoModel.from_config(cfg)
            hidden_size = int(cfg.hidden_size)
        else:
            self.encoder = AutoModel.from_pretrained(
                encoder_or_name, local_files_only=local_files_only
            )
            hidden_size = int(self.encoder.config.hidden_size)

        if gradient_checkpointing and hasattr(self.encoder, "gradient_checkpointing_enable"):
            self.encoder.gradient_checkpointing_enable(
                gradient_checkpointing_kwargs={"use_reentrant": False}
            )

        nhead = 8 if hidden_size % 8 == 0 else (4 if hidden_size % 4 == 0 else 1)
        self.num_codes = num_codes
        self.span_pooler = SelfAttentiveSpanPooler(hidden_size, dropout=dropout)
        self.cross_segment = CrossSegmentGatedEncoder(
            hidden_size, nhead=nhead, dropout=dropout, init_gate_bias=-2.0
        )
        self.domain_mil = AttentionMILPooler(hidden_size, num_queries=1)
        self.doc_mil = AttentionMILPooler(hidden_size, num_queries=num_codes)

        self.dropout = nn.Dropout(dropout)
        self.domain_head = nn.Linear(hidden_size, 1)
        self.doc_weight = nn.Parameter(torch.randn(num_codes, hidden_size) * 0.02)
        self.doc_bias = nn.Parameter(torch.zeros(num_codes))
        self.seg_head = nn.Sequential(
            nn.Dropout(dropout),
            nn.Linear(hidden_size * 2, hidden_size),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_size, num_codes),
        )

    def heads_state_dict(self) -> dict[str, torch.Tensor]:
        return {
            k: v
            for k, v in self.state_dict().items()
            if not k.startswith("encoder.")
        }

    def forward_documents(
        self,
        encoded_docs: Sequence[Mapping[str, Any]],
        pad_token_id: int,
        device: torch.device,
    ) -> dict[str, Any]:
        """Chạy 1 batch toàn bộ cửa sổ trượt, tái tạo trục H_doc rồi suy luận 3 tầng."""
        flat_windows: list[list[int]] = []
        doc_window_slices: list[tuple[int, int]] = []
        for doc in encoded_docs:
            w_start = len(flat_windows)
            for w in doc["windows"]:
                flat_windows.append(w["input_ids"])
            doc_window_slices.append((w_start, len(flat_windows)))

        max_w_len = max(len(w) for w in flat_windows)
        batch_ids = torch.full(
            (len(flat_windows), max_w_len), pad_token_id, dtype=torch.long, device=device
        )
        batch_mask = torch.zeros(
            (len(flat_windows), max_w_len), dtype=torch.long, device=device
        )
        for idx, w in enumerate(flat_windows):
            batch_ids[idx, : len(w)] = torch.tensor(w, dtype=torch.long, device=device)
            batch_mask[idx, : len(w)] = 1

        enc_out = self.encoder(input_ids=batch_ids, attention_mask=batch_mask)
        win_hidden = enc_out.last_hidden_state  # (W_total, max_w_len, H)
        hidden_size = win_hidden.size(-1)

        dom_logits: list[torch.Tensor] = []
        doc_logits: list[torch.Tensor] = []
        seg_logits_list: list[torch.Tensor] = []

        for doc, (w_s, w_e) in zip(encoded_docs, doc_window_slices, strict=True):
            total_tokens = int(doc["total_tokens"])
            prefix_len = int(doc["prefix_len"])

            # Cộng vùng chồng lấn out-of-place trên float32 để an toàn tuyệt đối với autograd
            acc = torch.zeros((total_tokens, hidden_size), device=device, dtype=torch.float32)
            cnt = torch.zeros((total_tokens, 1), device=device, dtype=torch.float32)
            for local_idx, w in enumerate(doc["windows"]):
                d_s, d_e = int(w["doc_start"]), int(w["doc_end"])
                span_len = d_e - d_s
                tok_vecs = win_hidden[w_s + local_idx, prefix_len : prefix_len + span_len].float()
                pos_idx = torch.arange(d_s, d_e, device=device, dtype=torch.long)
                acc = acc.index_add(0, pos_idx, tok_vecs)
                cnt = cnt.index_add(
                    0, pos_idx, torch.ones((span_len, 1), device=device, dtype=torch.float32)
                )

            h_doc = (acc / cnt.clamp_min(1.0)).to(win_hidden.dtype)
            s_init = self.span_pooler(h_doc, doc["seg_token_spans"])  # (S, H)
            s_ctx = self.cross_segment(s_init)  # (S, H)

            z_dom = self.domain_head(self.dropout(self.domain_mil(s_ctx).squeeze(0))).squeeze(-1)
            pooled_doc = self.dropout(self.doc_mil(s_ctx))  # (8, H)
            z_doc = (pooled_doc * self.doc_weight).sum(dim=-1) + self.doc_bias  # (8,)
            z_seg = self.seg_head(torch.cat([s_init, s_ctx], dim=-1))  # (S, 8)

            dom_logits.append(z_dom)
            doc_logits.append(z_doc)
            seg_logits_list.append(z_seg)

        return {
            "domain_logits": torch.stack(dom_logits, dim=0),
            "doc_logits": torch.stack(doc_logits, dim=0),
            "seg_logits_list": seg_logits_list,
        }


def compute_v4_loss(
    outputs: Mapping[str, Any],
    targets: Sequence[Mapping[str, Any]],
    dom_pos_weight: float = 1.0,
    doc_pos_weights: torch.Tensor | None = None,
    neg_code_seg_weight: float = 0.25,
) -> tuple[torch.Tensor, dict[str, float]]:
    """Hàm loss 3 tầng: mask 0.0 Tầng 3 cho mẫu ood; cân bằng câu hiếm cho mẫu recruitment."""
    dom_logits: torch.Tensor = outputs["domain_logits"]
    doc_logits: torch.Tensor = outputs["doc_logits"]
    seg_logits_list: Sequence[torch.Tensor] = outputs["seg_logits_list"]
    device = dom_logits.device

    y_dom = torch.tensor(
        [float(t["y_domain"]) for t in targets], device=device, dtype=torch.float32
    )
    y_doc = torch.tensor(
        [t["y_doc"] for t in targets], device=device, dtype=torch.float32
    )

    pw_dom = torch.tensor([dom_pos_weight], device=device, dtype=torch.float32)
    loss_domain = F.binary_cross_entropy_with_logits(dom_logits.float(), y_dom, pos_weight=pw_dom)

    pw_doc = doc_pos_weights.to(device=device, dtype=torch.float32) if doc_pos_weights is not None else None
    loss_doc = F.binary_cross_entropy_with_logits(doc_logits.float(), y_doc, pos_weight=pw_doc)

    seg_loss_sum = torch.tensor(0.0, device=device, dtype=torch.float32)
    seg_weight_sum = torch.tensor(0.0, device=device, dtype=torch.float32)
    for seg_logits, tgt in zip(seg_logits_list, targets, strict=True):
        if float(tgt["y_domain"]) < 0.5:
            continue
        y_seg = torch.tensor(tgt["y_seg"], device=device, dtype=torch.float32)  # (S, 8)
        num_segs = y_seg.size(0)
        if num_segs == 0:
            continue

        raw_bce = F.binary_cross_entropy_with_logits(
            seg_logits.float(), y_seg, reduction="none"
        )  # (S, 8)
        doc_vec = torch.tensor(tgt["y_doc"], device=device, dtype=torch.float32)  # (8,)
        code_weights = torch.where(
            doc_vec > 0.5,
            torch.ones_like(doc_vec),
            torch.full_like(doc_vec, neg_code_seg_weight),
        ).unsqueeze(0)  # (1, 8)

        n_pos_per_code = y_seg.sum(dim=0, keepdim=True)
        pos_boost = torch.clamp((num_segs - n_pos_per_code) / n_pos_per_code.clamp_min(1.0), 1.0, 6.0)
        cell_weights = code_weights * torch.where(y_seg > 0.5, pos_boost, torch.ones_like(y_seg))

        seg_loss_sum = seg_loss_sum + (raw_bce * cell_weights).sum()
        seg_weight_sum = seg_weight_sum + cell_weights.sum()

    loss_seg = seg_loss_sum / seg_weight_sum.clamp_min(1.0)
    total_loss = loss_domain + 1.2 * loss_doc + 1.0 * loss_seg
    return total_loss, {
        "loss_total": float(total_loss.detach().item()),
        "loss_domain": float(loss_domain.detach().item()),
        "loss_doc": float(loss_doc.detach().item()),
        "loss_seg": float(loss_seg.detach().item()),
    }


def quantize_fp16_roundtrip_(model: nn.Module) -> None:
    """Làm tròn tham số thực qua fp16 trước khi hiệu chuẩn ngưỡng để khớp CPU float32."""
    with torch.no_grad():
        for param in model.parameters():
            if param.is_floating_point():
                param.data.copy_(param.data.half().float())


def save_v4_checkpoint(
    model: JobShieldV4Model,
    tokenizer: Any,
    output_dir: Path,
    model_meta: Mapping[str, Any],
    thresholds: Mapping[str, Any],
) -> None:
    """Lưu checkpoint safetensors fp16 + v4_heads.pt + metadata + thresholds."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ckpt_dir = output_dir / "checkpoint"
    base_dir = ckpt_dir / "base_model"
    base_dir.mkdir(parents=True, exist_ok=True)

    enc_state_fp16 = {
        k: (v.detach().cpu().half().contiguous() if v.is_floating_point() else v.detach().cpu().contiguous())
        for k, v in model.encoder.state_dict().items()
    }
    model.encoder.save_pretrained(
        base_dir, state_dict=enc_state_fp16, safe_serialization=True
    )
    tokenizer.save_pretrained(ckpt_dir)

    heads_fp16 = {
        k: (v.detach().cpu().half().contiguous() if v.is_floating_point() else v.detach().cpu().contiguous())
        for k, v in model.heads_state_dict().items()
    }
    torch.save(heads_fp16, ckpt_dir / "v4_heads.pt")

    (output_dir / "model_meta.json").write_text(
        json.dumps(model_meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (output_dir / "thresholds.json").write_text(
        json.dumps(thresholds, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


class JobShieldV4Classifier:
    """Bộ suy luận CPU cho mô hình JobShield v4 (PhoBERT / XLM-R / mDeBERTa-v3)."""

    def __init__(
        self,
        model_dir: Path,
        segmenter_dir: Path | None = None,
        segmenter: Any | None = None,
    ) -> None:
        self.model_dir = Path(model_dir).resolve()
        meta = json.loads((self.model_dir / "model_meta.json").read_text(encoding="utf-8"))
        self.thresholds: dict[str, Any] = json.loads(
            (self.model_dir / "thresholds.json").read_text(encoding="utf-8")
        )
        self.model_name: str = str(meta.get("model_name", self.model_dir.name))
        self.max_length: int = int(meta.get("max_length", 256))
        self.requires_word_segmenter: bool = bool(meta.get("requires_word_segmenter", False))

        ckpt_dir = self.model_dir / "checkpoint"
        self.tokenizer = AutoTokenizer.from_pretrained(ckpt_dir, local_files_only=True)
        self.pad_token_id: int = (
            int(self.tokenizer.pad_token_id) if self.tokenizer.pad_token_id is not None else 0
        )

        self.model = JobShieldV4Model(
            ckpt_dir / "base_model",
            num_codes=len(CODES),
            local_files_only=True,
        )
        heads = torch.load(ckpt_dir / "v4_heads.pt", map_location="cpu", weights_only=True)
        missing, unexpected = self.model.load_state_dict(heads, strict=False)
        if unexpected or any(not k.startswith("encoder.") for k in missing):
            raise ValueError(
                f"v4_heads.pt không khớp kiến trúc: missing={missing}, unexpected={unexpected}"
            )
        self.model.float().eval()

        self.segmenter = segmenter
        self.segmenter_lock = Lock()
        if self.requires_word_segmenter and self.segmenter is None:
            if segmenter_dir is None:
                raise ValueError("Mô hình yêu cầu VnCoreNLP nhưng chưa truyền segmenter_dir.")
            import py_vncorenlp

            seg_path = Path(segmenter_dir).resolve()
            with chdir(seg_path):
                self.segmenter = py_vncorenlp.VnCoreNLP(
                    annotators=["wseg"], save_dir=str(seg_path)
                )

    @torch.inference_mode()
    def predict_logits(
        self,
        sentences: Sequence[Mapping[str, Any]] | None = None,
        raw_text: str | None = None,
    ) -> dict[str, Any]:
        _, segments = align_segments_to_raw_text(raw_text=raw_text, sentences=sentences)
        if not segments:
            return {"segments": [], "domain_logit": -40.0, "doc_logits": [-40.0] * len(CODES), "seg_logits": []}

        if self.segmenter is not None:
            with self.segmenter_lock:
                encoded = encode_document_windows(
                    segments, self.tokenizer, self.max_length, segmenter=self.segmenter
                )
        else:
            encoded = encode_document_windows(segments, self.tokenizer, self.max_length)

        out = self.model.forward_documents(
            [encoded], pad_token_id=self.pad_token_id, device=torch.device("cpu")
        )
        return {
            "segments": segments,
            "domain_logit": float(out["domain_logits"][0].item()),
            "doc_logits": out["doc_logits"][0].tolist(),
            "seg_logits": out["seg_logits_list"][0].tolist(),
        }

    @torch.inference_mode()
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

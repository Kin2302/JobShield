"""Dịch vụ suy luận AI JobShield v4 (xlm-roberta-base, thuần CPU không Java)."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import FastAPI, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from modeling_v4 import JobShieldV4Classifier
from segment_splitter_v2 import align_segments_to_raw_text

_parents = Path(__file__).resolve().parents
REPO_ROOT = _parents[2] if len(_parents) > 2 else Path(__file__).resolve().parent
DEFAULT_MODEL_DIR = REPO_ROOT / "models" / "v4" / "jobshield-xlmr-v4"
MAX_TEXT_LENGTH = 10_000
MAX_SENTENCES = 500


class Sentence(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=MAX_TEXT_LENGTH)
    type: Literal["posting", "message", "unknown"] | None = None
    speaker: Literal["applicant", "recruiter", "unknown"] | None = None

    @field_validator("id", "text")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Nội dung chứa ký tự không hợp lệ.")
        if not value.strip():
            raise ValueError("ID và nội dung câu phải có giá trị.")
        return value


class AnalyzeRequest(BaseModel):
    raw_text: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT_LENGTH)
    sentences: list[Sentence] | None = Field(default=None, min_length=1, max_length=MAX_SENTENCES)

    @field_validator("raw_text")
    @classmethod
    def validate_raw_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "\x00" in value:
            raise ValueError("Nội dung chứa ký tự không hợp lệ.")
        if not value.strip():
            raise ValueError("Nội dung raw_text phải có giá trị.")
        return value

    @model_validator(mode="after")
    def validate_contract(self) -> AnalyzeRequest:
        if self.raw_text is None and not self.sentences:
            raise ValueError("Cần cung cấp raw_text hoặc danh sách sentences.")

        if self.sentences is not None:
            total_len = (
                len(self.raw_text)
                if self.raw_text is not None
                else sum(len(s.text) for s in self.sentences)
            )
            if total_len > MAX_TEXT_LENGTH:
                raise ValueError("Tổng độ dài nội dung vượt quá giới hạn 10.000 ký tự.")

        align_segments_to_raw_text(
            raw_text=self.raw_text,
            sentences=[s.model_dump() for s in self.sentences] if self.sentences else None,
        )
        return self


class Finding(BaseModel):
    code: str
    evidence_sentence_ids: list[str]


class AnalyzeResponse(BaseModel):
    label: Literal["suspicious", "not_detected"]
    findings: list[Finding]


@asynccontextmanager
async def lifespan(app: FastAPI):
    model_dir = Path(os.environ.get("JOBSHIELD_MODEL_DIR", DEFAULT_MODEL_DIR))
    app.state.classifier = JobShieldV4Classifier(model_dir=model_dir)
    app.state.infer_lock = Lock()
    yield


_disable_docs = os.environ.get("JOBSHIELD_DISABLE_DOCS", "").strip().lower() in {"1", "true", "yes"}
app = FastAPI(
    title="JobShield AI",
    lifespan=lifespan,
    docs_url=None if _disable_docs else "/docs",
    redoc_url=None if _disable_docs else "/redoc",
    openapi_url=None if _disable_docs else "/openapi.json",
)


@app.get("/health")
def health(request: Request):
    model_name = getattr(request.app.state.classifier, "model_name", "jobshield-xlmr-v4")
    return {"status": "ok", "model": model_name}


@app.post("/analyze", response_model=AnalyzeResponse)
def analyze(body: AnalyzeRequest, request: Request):
    sentences = [s.model_dump() for s in body.sentences] if body.sentences else None
    with request.app.state.infer_lock:
        return request.app.state.classifier.predict(sentences=sentences, raw_text=body.raw_text)

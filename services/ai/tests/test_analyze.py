from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import main

S1 = {"id": "c1", "text": "Tuyển nhân viên bán thời gian."}
S2 = {"id": "c2", "text": "Nhà tuyển dụng: Em chuyển tiền cọc trước nhé."}
RAW_TWO = f"{S1['text']}\n{S2['text']}"


@pytest.fixture
def api(monkeypatch):
    classifier = Mock()
    classifier.model_name = "jobshield-xlmr-v4"
    load = Mock(return_value=classifier)
    monkeypatch.setattr(main, "JobShieldV4Classifier", load)
    monkeypatch.setenv("JOBSHIELD_MODEL_DIR", "test-xlmr-v4-dir")

    with TestClient(main.app) as client:
        yield client, classifier, load


def test_health_endpoint_reports_v4_model_name(api):
    client, _, _ = api
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "model": "jobshield-xlmr-v4"}


@pytest.mark.parametrize(
    "prediction",
    [
        {"label": "not_detected", "findings": []},
        {
            "label": "suspicious",
            "findings": [{"code": "G01", "evidence_sentence_ids": ["c2"]}],
        },
    ],
)
def test_analyze_accepts_raw_text_and_sentences(api, prediction):
    client, classifier, load = api
    classifier.predict.return_value = prediction

    response = client.post(
        "/analyze",
        json={"raw_text": RAW_TWO, "sentences": [S1, S2]},
    )
    assert response.status_code == 200
    assert response.json() == prediction
    load.assert_called_once()
    classifier.predict.assert_called_once()
    kwargs = classifier.predict.call_args.kwargs
    assert kwargs["raw_text"] == RAW_TWO
    assert len(kwargs["sentences"]) == 2
    assert kwargs["sentences"][0]["id"] == "c1"
    assert kwargs["sentences"][1]["text"] == S2["text"]


def test_analyze_accepts_raw_text_only_and_10000_char_single_sentence(api):
    client, classifier, _ = api
    classifier.predict.return_value = {"label": "not_detected", "findings": []}

    r1 = client.post("/analyze", json={"raw_text": "Tuyển nhân viên văn phòng."})
    assert r1.status_code == 200

    long_sentence = "a" * 10_000
    r2 = client.post(
        "/analyze",
        json={
            "raw_text": long_sentence,
            "sentences": [{"id": "c1", "text": long_sentence}],
        },
    )
    assert r2.status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"raw_text": "   "},
        {"raw_text": "a" * 10_001},
        {"raw_text": "Tin\x00ẩn"},
        {"sentences": []},
        {"sentences": [S1, S1]},
        {"sentences": [{"id": " ", "text": "Hợp lệ."}]},
        {"sentences": [{"id": "c1", "text": "   "}]},
        {"sentences": [{"id": "c1", "text": "Tin\x00ẩn"}]},
        {"sentences": [{"id": "c1", "text": "x" * 10_001}]},
        {"sentences": [{"id": f"c{i}", "text": "a"} for i in range(501)]},
        {"sentences": [{"id": "c1", "text": "a" * 5001}, {"id": "c2", "text": "b" * 5000}]},
        {"raw_text": "Câu một. Câu hai.", "sentences": [{"id": "c1", "text": "Sai lệch."}]},
    ],
)
def test_invalid_request_stops_before_prediction(api, body):
    client, classifier, _ = api

    response = client.post("/analyze", json=body)

    assert response.status_code == 422
    classifier.predict.assert_not_called()


def test_concurrent_requests_are_serialized_by_infer_lock(api):
    client, classifier, _ = api
    counter_lock = threading.Lock()
    in_flight = 0
    max_concurrent = 0

    def slow_predict(**_kwargs):
        nonlocal in_flight, max_concurrent
        with counter_lock:
            in_flight += 1
            max_concurrent = max(max_concurrent, in_flight)
        time.sleep(0.08)
        with counter_lock:
            in_flight -= 1
        return {"label": "not_detected", "findings": []}

    classifier.predict.side_effect = slow_predict

    def post_once(idx: int):
        return client.post("/analyze", json={"raw_text": f"Tin tuyển dụng số {idx}."})

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(post_once, range(4)))

    assert all(r.status_code == 200 for r in responses)
    assert max_concurrent == 1

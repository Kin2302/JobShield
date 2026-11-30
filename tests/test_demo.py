"""Kiểm tra HTTP toàn luồng v4 qua cổng công khai duy nhất (Frontend Nginx :5173 -> Backend .NET 10 -> AI xlmr-v4)."""

import os

import httpx
import pytest


BASE_URL = os.getenv("JOBSHIELD_BASE_URL", "http://127.0.0.1:5173")
V4_CODES = {"G01", "G02", "G03", "G04", "G05", "G06", "G07", "G08"}


def test_frontend_is_served_from_build():
    response = httpx.get(BASE_URL, timeout=5)
    assert response.status_code == 200
    assert '<html lang="vi">' in response.text
    assert "/assets/" in response.text


def test_public_health_endpoint_ok():
    response = httpx.get(f"{BASE_URL}/health", timeout=5)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "   "}, {}, {"text": None}, {"text": 123}])
def test_backend_rejects_invalid_input(body):
    response = httpx.post(f"{BASE_URL}/api/analyze", json=body, timeout=10)
    assert response.status_code == 400


@pytest.mark.parametrize(
    "text",
    [
        "Em cần nộp phí hồ sơ 500.000đ trước khi nhận việc.",
        "HR: Em ứng trước 300k thanh toán đơn hàng giúp shop, hệ thống hoàn gốc và cộng 10% hoa hồng.",
    ],
)
def test_end_to_end_suspicious_cases_return_v4_catalog_and_valid_offsets(text):
    response = httpx.post(f"{BASE_URL}/api/analyze", json={"text": text}, timeout=30)
    assert response.status_code == 200
    data = response.json()

    assert data["label"] == "suspicious"
    assert data["splitSource"] == "local"
    assert data["catalogVersion"] == "2.0"

    utf16 = text.encode("utf-16-le")
    sent_ids = set()
    prev_end = 0
    for sent in data["sentences"]:
        assert sent["start"] >= prev_end
        assert sent["end"] > sent["start"]
        sliced = utf16[sent["start"] * 2 : sent["end"] * 2].decode("utf-16-le")
        assert sliced == sent["text"]
        sent_ids.add(sent["id"])
        prev_end = sent["end"]

    codes = {f["code"] for f in data["findings"]}
    assert len(codes) > 0
    assert codes <= V4_CODES
    for finding in data["findings"]:
        assert len(finding["evidenceSentenceIds"]) > 0
        assert set(finding["evidenceSentenceIds"]) <= sent_ids
        assert finding["code"] in data["explanations"]
    assert len(data["cases"]) > 0


@pytest.mark.parametrize(
    "text",
    [
        (
            "Tuyển nhân viên kế toán làm việc tại văn phòng Quận 7, TP.HCM.\n"
            "Mức lương 12-15 triệu/tháng, đóng BHXH đầy đủ.\n"
            "Ứng viên không phải nộp bất kỳ khoản phí nào. Gửi CV về hr@anphat.vn."
        ),
        "Mai chuyển cọc phòng trọ 2 triệu vào STK 1903xxxxxxxx cho bác chủ nhà nhé.",
    ],
)
def test_end_to_end_clean_and_ood_return_not_detected(text):
    response = httpx.post(f"{BASE_URL}/api/analyze", json={"text": text}, timeout=30)
    assert response.status_code == 200
    data = response.json()
    assert data["label"] == "not_detected"
    assert data["findings"] == []
    assert data["splitSource"] == "local"
    assert len(data["sentences"]) >= 1

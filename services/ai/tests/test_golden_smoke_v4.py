"""Golden Smoke 8 ca TC1-TC4 nạp model jobshield-xlmr-v4 thật và in nhãn + câu tô vàng."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from modeling_v4 import JobShieldV4Classifier
from segment_splitter_v2 import split_segments_v2

REPO_ROOT = Path(__file__).resolve().parents[3]
MODEL_DIR = REPO_ROOT / "models" / "v4" / "jobshield-xlmr-v4"

GOLDEN_CASES = [
    {
        "id": "TC1_ood_rent_deposit",
        "raw_text": "Mai chuyển cọc phòng trọ 2 triệu vào STK 1903xxxxxxxx cho bác chủ nhà nhé.",
        "expected_label": "not_detected",
        "expected_codes": set(),
    },
    {
        "id": "TC1_ood_news",
        "raw_text": "Mưa lớn kèm lốc xoáy làm sập, tốc mái nhiều ngôi nhà ở miền Tây, lực lượng chức năng đang hỗ trợ người dân.",
        "expected_label": "not_detected",
        "expected_codes": set(),
    },
    {
        "id": "TC2_clean_jd_no_fee",
        "raw_text": (
            "Tuyển nhân viên kế toán làm việc tại văn phòng Quận 7, TP.HCM.\n"
            "Mức lương 12-15 triệu/tháng, đóng BHXH đầy đủ.\n"
            "Ứng viên không phải nộp bất kỳ khoản phí nào. Gửi CV về hr@anphat.vn."
        ),
        "expected_label": "not_detected",
        "expected_codes": set(),
    },
    {
        "id": "TC2_applicant_question_negated",
        "raw_text": (
            "Ứng viên: Nhận lớp gia sư có phải đóng cọc 500k không chị?\n"
            "HR: Trung tâm không thu phí nhận lớp em nhé."
        ),
        "expected_label": "not_detected",
        "expected_codes": set(),
    },
    {
        "id": "TC3_G01_fee_deposit",
        "raw_text": (
            "HR: Chào em, bên anh đã duyệt hồ sơ của em.\n"
            "Ứng viên: Dạ em cần chuẩn bị gì ạ?\n"
            "HR: Em chuyển khoản trước 500.000đ tiền phí hồ sơ để bên anh giữ suất nhé."
        ),
        "expected_label": "suspicious",
        "expected_codes": {"G01"},
    },
    {
        "id": "TC3_G02_task_prepay",
        "raw_text": (
            "HR: Công việc CTV xử lý đơn hàng online tại nhà.\n"
            "HR: Em ứng trước 450.000đ thanh toán đơn đầu, hệ thống sẽ hoàn gốc và cộng 15% hoa hồng ngay sau 5 phút."
        ),
        "expected_label": "suspicious",
        "expected_codes": {"G02"},
    },
    {
        "id": "TC3_G05_bank_account",
        "raw_text": (
            "Cần thuê tài khoản ngân hàng đứng tên sinh viên để nhận chuyển khoản cho công ty, trả công 2 triệu/tháng.\n"
            "Bạn chỉ cần mở thẻ mới rồi giao lại thông tin đăng nhập app ngân hàng cho bên mình."
        ),
        "expected_label": "suspicious",
        "expected_codes": {"G05"},
    },
    {
        "id": "TC4_long_precision_no_spillover",
        "raw_text": (
            "Thông báo tuyển dụng nhân viên hỗ trợ khách hàng trực tuyến.\n"
            "Thời gian làm việc linh hoạt theo ca sáng hoặc chiều.\n"
            "Môi trường làm việc trẻ trung, có người hướng dẫn chi tiết.\n"
            "Ứng viên quan tâm chuẩn bị điện thoại có kết nối mạng.\n"
            "Để hoàn tất kích hoạt tài khoản nội bộ, bạn cần tải file APK ngoài cửa hàng ứng dụng và bật chia sẻ màn hình cho kỹ thuật viên thao tác."
        ),
        "expected_label": "suspicious",
        "expected_codes": {"G06"},
        "max_highlighted_segments": 2,
    },
]


@pytest.fixture(scope="module")
def xlmr_v4():
    if not (MODEL_DIR / "model_meta.json").exists():
        msg = f"Thiếu model xlmr-v4 tại {MODEL_DIR}."
        if os.getenv("JOBSHIELD_REQUIRE_MODEL") == "1":
            pytest.fail(msg)
        pytest.skip(msg)
    return JobShieldV4Classifier(model_dir=MODEL_DIR)


@pytest.mark.parametrize("case", GOLDEN_CASES, ids=[c["id"] for c in GOLDEN_CASES])
def test_golden_smoke_xlmr_v4(xlmr_v4: JobShieldV4Classifier, case: dict) -> None:
    segments = split_segments_v2(case["raw_text"])
    result = xlmr_v4.predict(sentences=segments, raw_text=case["raw_text"])

    seg_by_id = {s["id"]: s["text"] for s in segments}
    pred_codes = {f["code"] for f in result["findings"]}
    highlighted_ids = [sid for f in result["findings"] for sid in f["evidence_sentence_ids"]]
    highlighted_texts = [f"[{sid}] {seg_by_id[sid]}" for sid in highlighted_ids]

    print(
        f"\n[SMOKE] {case['id']} -> label={result['label']} codes={sorted(pred_codes)} "
        f"highlights={highlighted_texts}"
    )

    assert result["label"] == case["expected_label"]
    if case["expected_label"] == "not_detected":
        assert result["findings"] == []
    else:
        assert case["expected_codes"] <= pred_codes
        assert len(highlighted_ids) > 0
        if "max_highlighted_segments" in case:
            assert len(set(highlighted_ids)) <= case["max_highlighted_segments"]

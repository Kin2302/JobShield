# Đặc tả Xây dựng `Dataset v4` (`D:/DACN/data/v4/`)

**Ngày chốt:** 28/11/2026 · **Thứ tự triển khai:** `Data-First` (Xây trọn 100% `Dataset v4` trước → Viết trọn bộ Lõi AI `v4` bên Python & Train Colab → Chấm đối đầu & Đồng bộ C# → Pilot W08)  
**Tài liệu liên quan:** [Kiến trúc Lõi AI v4](file:///d:/DACN/JobShield/docs/research/v4-core-ai-architecture.md) · [Kiểm kê kho dữ liệu thật](file:///d:/DACN/JobShield/docs/research/v4-real-data-inventory.md) · [Codebook v3 (`G01`–`G08`)](file:///d:/DACN/data/v3/CODEBOOK.md)

---

## 1. Mục tiêu & 3 Yêu cầu mới so với `Dataset v3`

`Dataset v4` được thiết kế đồng bộ 1-1 với Kiến trúc Lõi AI `v4` nhằm giải quyết dứt điểm 3 thiếu hụt của `Dataset v3`:
1. **Bổ sung khối Ngoài miền tuyển dụng (`ood`):** Dạy Cổng 1 (`Domain Head`) chặn cứng tin tức, SMS/chat đời thường, giao dịch cá nhân nhạy cảm (*cọc trọ, trả nợ, STK, Zalo*) và cả tin lừa đảo ngoài tuyển dụng (giả công an/ngân hàng) để kéo `TC1 FPR` từ `31,4%` xuống **`≤ 5%`**.
2. **Tăng tỷ trọng bài dài & hội thoại dài có câu sạch xen câu lừa:** Giúp Cổng 2 & Cổng 3 học cách tách ranh giới, giữ ý gốc của từng câu để không tô vàng lan (`TC4`) và bắt được chiêu rải nhiều lượt (`TC3B`).
3. **Chuẩn hóa văn bản tự nhiên (`raw_text`):** Bỏ hoàn toàn tiền tố nhân tạo `"unknown unknown:"` và thẻ ngoặc vuông kiểu `[PHONE]`/`[URL]`; thay PII thật bằng dạng ẩn danh tự nhiên để đầu vào lúc train khớp sát thực tế người dùng dán vào App.

---

## 2. Chiến lược nguồn & Quy mô 3 khối (~1.900–2.100 mẫu)

### Chiến lược nguồn (đã chốt)
- **`train.jsonl` (~1.600 mẫu) — Lai 2 lớp có kiểm soát:**
  - Ưu tiên tối đa nguồn thật sẵn có (`data/v3` trừ `test-v3-64`, `datasets/raw/VietJobs/VietJobs.csv`, `VNPhish`, `vietnamese_sms_dataset`, `jobshield-crawl`, `supplement`, open dataset Apache-2.0 `NamSyntax/vietnamese-news-classification`, và crawl bổ sung qua Tavily/Crawl4AI).
  - Với các nhóm thiếu sâu (`G03`, `G04`, `G06`, `G07`) và tình huống ẩn ý / bài dài, tái dựng bám sát vụ việc thật trên báo chí/công an (gắn rõ `origin = "grounded_reconstructed"` trong dữ liệu và `provenance.jsonl`).
- **`validation.jsonl` (~150 mẫu) & `test.jsonl` (~150 mẫu) — 100% nguồn thật trực tiếp độc lập:**
  - Tuyệt đối không đưa mẫu tái dựng/giả lập vào `validation` và `test`.
  - Loại bỏ sạch **11 mẫu tường thuật báo chí ngôi thứ 3** từng tồn tại trong `v3` (`val` 5 + `test` 5 + `train` 1), thay bằng tin đăng hoặc hội thoại trực tiếp đúng đầu vào người dùng dán vào App.

### Phân bổ chi tiết theo 3 khối

| Khối dữ liệu | `train` (~1.600) | `val` (~150, 100% thật) | `test / PQ-v2` (~150, 100% thật) | Nguồn ưu tiên khai thác |
| --- | ---: | ---: | ---: | --- |
| **1. Lừa đảo tuyển dụng (`recruitment` · `G01`–`G08`)** | **~600** *(~65–85/nhóm; tăng bài dài 8–25 dòng & chat 6–16 lượt, ẩn ý)* | **~50** *(≥ 5/nhóm)* | **~60** *(≥ 6/nhóm; phủ `TC3A` rõ ràng & `TC3B` ẩn ý)* | Mẫu thật trực tiếp từ `data/v3` (`train`/`val` không trùng `test-v3-64`), `jobshield-crawl`, `supplement`, `VNPhish` (nhánh việc làm), crawl bổ sung Tavily/Crawl4AI; riêng `train` bù có kiểm soát bằng mẫu tái dựng bám sát vụ thật cho `G03`–`G07`. |
| **2. Tuyển dụng sạch & Âm khó (`recruitment` · `TC2`)** | **~550** *(JD dài + chat phỏng vấn sạch + câu hỏi ngược)* | **~50** | **~45** | JD dài thật từ `datasets/raw/VietJobs/VietJobs.csv`, `tinixai/vietnamese-job-descriptions`, âm khó thật `v3`, hội thoại sạch nhiều lượt & câu hỏi ngược (*"có đóng cọc không chị?"*, live-coding, mở TK lương chính chủ). |
| **3. Ngoài miền tuyển dụng (`ood` · `TC1`)** | **~450** *(200 tin tức/SMS + 150 giao dịch đời thường nhạy cảm + 100 lừa đảo giả công an/ngân hàng)* | **~50** *(đủ cả 3 nhánh con)* | **~45** *(đủ cả 3 nhánh con)* | Tin tức Apache-2.0 (`NamSyntax/vietnamese-news-classification`), SMS/chat đời thường (`vietnamese_sms_dataset`), giao dịch cá nhân nhạy cảm (*cọc trọ, trả nợ, STK, Zalo*), và lừa đảo giả công an/ngân hàng từ `VNPhish` (gắn `domain_label = "ood"`). |

> [!IMPORTANT]
> **Lý do `validation` cần ~50 mẫu `OOD` + ~50 mẫu tuyển dụng sạch:** Ở Chặng 2, bộ khóa ngưỡng bắt buộc khóa cứng **`FPR ≤ 5%`** trên `validation` cho cả `TC1` và `TC2`. Có ~50 mẫu mỗi loại giúp bước nhảy 1 mẫu (~2%) đủ mịn để tìm ngưỡng ổn định trước khi đem thi trên `test`.

---

## 3. Schema JSONL chuẩn & Quy tắc Ẩn danh PII

### Schema 1 dòng JSONL (`D:/DACN/data/v4/{train,validation,test}.jsonl`)
```json
{
  "sample_id": "JS-V4-0001",
  "split_group_id": "GRP-V4-0001",
  "domain_label": "recruitment",
  "overall_label": "suspicious",
  "channel": "message",
  "raw_text": "HR: Tuyển CTV nhập liệu tại nhà.\nHR: Lương nhận theo ngày; em đóng trước 300.000đ phí kích hoạt mã CTV.",
  "evidence_spans": [
    {
      "code": "G01",
      "start": 59,
      "end": 107,
      "text": "em đóng trước 300.000đ phí kích hoạt mã CTV."
    }
  ],
  "origin": "real",
  "human_reviewed": true
}
```
- `domain_label`: `"recruitment"` hoặc `"ood"`.
- `overall_label`: `"suspicious"` (khi `domain_label == "recruitment"` và `evidence_spans` không rỗng) hoặc `"not_detected"` (khi `evidence_spans == []`, bao gồm toàn bộ mẫu `ood` và tuyển dụng sạch).
- `channel`: `"posting"`, `"message"`, hoặc `"ood"`.
- `evidence_spans`: Tọa độ ký tự khớp chính xác `raw_text[start:end] == text`, khoanh trọn câu/vế theo ranh giới tách câu `\n`, `. ! ?`, `;` (ngoại lệ số tiền/viết tắt/`1.`/URL).

### Quy tắc ẩn danh PII dạng tự nhiên (đã chốt)
- **Che 100% thông tin định danh cá nhân thật:**
  - Số điện thoại: thay bằng `09xx.xxx.xxx` / `03xx.xxx.xxx` / `0900000001`.
  - Số tài khoản ngân hàng: thay bằng `1903xxxxxxxx` / `0123xxxxxxxx`.
  - Link/domain riêng & kênh liên hệ: thay bằng `https://tuyen-dung.example.vn`, `zalo.me/xxxxx`, `@tuyendung_demo`.
  - Email & tên cá nhân thật: thay bằng `hr@example.vn`, tên giả phổ biến.
- **Giữ nguyên 100% số tiền** (`300.000đ`, `500k`, `2 triệu`, `11 triệu`).
- **Cấm tuyệt đối** dùng thẻ ngoặc vuông kiểu cũ (`[PHONE]`, `[BANK_ACCOUNT]`, `[URL]`, `[MONEY]`) trong `Dataset v4`.

---

## 4. Tổ chức tập đánh giá & Kiểm định 5 lớp trước khi đóng gói

1. **Gộp `test v4` làm chính bộ thi cuối `product-quality-v2`:**
   - Gồm ~150 mẫu nguồn thật độc lập, cơ cấu **45% bài dài (8–25 dòng) / 40% chat dài (6–16 lượt) / 15% tin ngắn (2–4 dòng)**, phủ đủ `TC1`–`TC4`.
   - Khóa kín hoàn toàn trong suốt quá trình xây dựng & huấn luyện; chỉ mở ra chấm đối đầu ở Chặng 3.
2. **Bảo toàn nguyên vẹn các bộ dữ liệu lịch sử:**
   - Giữ nguyên `D:/DACN/data/v1/`, `D:/DACN/data/v2/`, `D:/DACN/data/v3/`.
   - **Khóa riêng `data/v3/test.jsonl` (`test-v3-64`)** làm mốc đối chiếu lịch sử giữa `v3` và `v4` — cấm tuyệt đối đưa mẫu của `test-v3-64` vào `train v4`.
3. **5 lớp kiểm định tự động & rà nhãn trước khi xuất `jobshield-v4-bundle.zip`:**
   - **Lớp 1 (Ranh giới câu & UTF-16):** Mọi `evidence_spans` đều khớp trọn ranh giới tách câu (`\n`, `. ! ?`, `;`), `raw_text[start:end] == text`, 0 lỗi tọa độ UTF-16.
   - **Lớp 2 (Sạch PII):** 0 SĐT/STK/email/link thật còn sót, 0 thẻ ngoặc vuông `[...]`.
   - **Lớp 3 (Chống rò rỉ 5 chiều):** 0 trùng lặp `sample_id`, `split_group_id`, văn bản chuẩn hóa và 6-gram giữa `train v4`, `val v4`, `test v4 (PQ-v2)` và `test-v3-64`.
   - **Lớp 4 (Rà mù độc lập & Cohen's kappa):** Rà mù bằng 2 AI độc lập đo Cohen's kappa; mọi ca bất đồng đưa vào `review-queue.jsonl` để người phụ trách phân xử dứt điểm (`0` ca treo trước khi đóng gói).
   - **Lớp 5 (Hồ sơ & Đóng gói):** Xuất `manifest.json` (số lượng + SHA-256), `provenance.jsonl`, cập nhật [STATUS.md](file:///d:/DACN/JobShield/tools/data-collection/STATUS.md) và đóng `jobshield-v4-bundle.zip`.

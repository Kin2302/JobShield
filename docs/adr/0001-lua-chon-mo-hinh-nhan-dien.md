# ADR 001 — Lựa chọn mô hình nhận diện cho JobShield

## Trạng thái (Status)

Đã chấp nhận cho phiên bản phát hành **`v1.0`** (`jobshield-xlmr-v4`), cập nhật ngày `01/12/2026`. TF-IDF + Logistic Regression (`tfidf-v4`) được giữ làm baseline đối chiếu theo đề cương (`CH1`/`H1`).

## Bối cảnh (Context)

JobShield phân loại tin tuyển dụng và hội thoại tiếng Việt theo 8 nhóm hành vi lừa đảo lõi `G01`–`G08` ([Codebook v3](../../data/v3/CODEBOOK.md)) và phải trả về câu bằng chứng cụ thể (`<mark>`). Quá trình thực nghiệm diễn ra qua hai giai đoạn:

1. **Giai đoạn v1–v3 (`phobert-v3-typeA`, `v0.9`):** Dùng `vinai/phobert-base` + `VnCoreNLP` (yêu cầu Java). Trên bộ `test-v3-64` đạt `F1 = 0,8667`, nhưng khi kiểm thử trên bộ `PQ-v2` (`143` mẫu văn bản thô gồm cả tin ngoài miền `ood` như cho thuê trọ, tin thời sự, lừa đảo tài chính không phải tuyển dụng), `phobert-v3-typeA` gặp **`FPR_TC1 = 36,17%` (`17/47`)**, kéo `F1` tổng xuống `0,8376` và `Seg SpanF1 = 0,2710`.
2. **Giai đoạn v4 (`PQ-v2`, đối đầu 5 mô hình):** Huấn luyện lại trên tập dữ liệu mở rộng có phân biệt ngoài miền (`ood`), tuyển dụng sạch khó (`hard_negative_real`) và bỏ phụ thuộc Java/`VnCoreNLP`. Kết quả đo trên `PQ-v2` (`143` mẫu `raw_text`, thuần CPU):

| Mô hình | `FPR_TC1` (`ood`, /47) | `FPR_TC2` (Sạch, /45) | `Precision` | `Recall` (/51) | `F1` | `Seg SpanF1` | `Exact` (/143) | Đỉnh RAM (OS) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `phobert-v3-typeA` (`v0.9`) | `36,17%` (`17/47`) | `0,00%` | `74,24%` | `96,08%` (`49/51`) | `0,8376` | `0,2710` | `80/143` | `1.208 MB` |
| `tfidf-v4` (Baseline) | `0,00%` | `0,00%` | `100,00%` | `70,59%` (`36/51`) | `0,8276` | `0,5512` | `108/143` | `172 MB` |
| `jobshield-phobert-v4` | `2,13%` (`1/47`) | `2,22%` (`1/45`) | `95,56%` | `84,31%` (`43/51`) | `0,8958` | `0,6154` | `116/143` | `1.289 MB` |
| **`jobshield-xlmr-v4` (`v1.0`)** | **`2,13%` (`1/47`)** | **`0,00%` (`0/45`)** | **`97,92%`** | **`92,16%` (`47/51`)** | **`0,9495`** | **`0,6525`** | **`117/143`** | `2.212 MB` |
| `jobshield-mdeberta-v4` | `2,13%` | `2,22%` | `95,24%` | `78,43%` (`40/51`) | `0,8602` | `0,5736` | `115/143` | `2.134 MB` |

Chi tiết số liệu được lưu tại [Báo cáo đối đầu 5 mô hình v4](../../tests/evaluation/v4-model-comparison/REPORT.md).

## Quyết định (Decision)

Chốt sử dụng **`jobshield-xlmr-v4`** (dựa trên `xlm-roberta-base`, giấy phép MIT) làm mô hình nhận diện chính thức cho JobShield `v1.0`:

- **Kiến trúc hai cổng chung encoder (`modeling_v4.py`):** 1 encoder `xlm-roberta-base` + cổng miền/nhãn tổng (`tau_domain = 0,85`) + 8 đầu ra `G01`–`G08` theo câu (tối ưu ngưỡng trên tập validation), bảo đảm bất biến `suspicious` khi và chỉ khi `findings` khác rỗng.
- **Loại bỏ `VnCoreNLP` / Java:** XLM-RoBERTa dùng SentencePiece trực tiếp trên văn bản thô, xử lý tốt cả tin viết không dấu/lẫn ký tự đặc biệt (`[LazaDa_Mall]`, `t.me/...`), rút ngắn độ trễ Docker CPU xuống **`p50 = 49,05 ms`, `p95 = 157,47 ms`**.
- **Liên hệ giả thuyết nghiên cứu (`CH1`/`H1`):** Đề cương ban đầu nêu PhoBERT; trong thực nghiệm, `jobshield-phobert-v4` đã được huấn luyện và đánh giá đầy đủ (`F1 = 0,8958`), còn `jobshield-xlmr-v4` vượt `tfidf-v4` (`+12,19` điểm % `F1`, vượt ngưỡng `+10` điểm %) và vượt `jobshield-phobert-v4` (`+5,37` điểm % `F1`, `+7,85` điểm % `Recall`). Chuyển đổi này được ghi nhận minh bạch để báo cáo GVHD.

## Hệ quả (Consequences)

- Checkpoint `models/v4/jobshield-xlmr-v4/` (~`565 MB`, nạp an toàn bằng `safetensors` + `torch.load(..., weights_only=True)`) được mount chỉ đọc vào container AI; không cần JDK 21 trong image AI.
- Đỉnh RAM container AI trong Docker dưới tải đồng thời 10 người là **`1,813 GiB`** (dưới trần `2,5 GB`), chạy ổn định trên VM `4 GB RAM + 4 GB swap`.
- Còn 4 ca sót (`FN`) trên `PQ-v2` (tin cực ngắn hoặc ẩn dụ sâu) và 1 ca ngoài miền (`JS-V4-0006`); được ghi nhận vào mục Hạn chế của Chương 4.

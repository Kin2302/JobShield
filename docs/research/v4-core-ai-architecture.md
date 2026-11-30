# Đặc tả Kiến trúc Lõi AI JobShield `v4`

**Ngày chốt:** 28/11/2026 · **Thứ tự triển khai:** `Data-First` (Xây trọn 100% `Dataset v4` trước → Viết trọn bộ Lõi AI `v4` bên Python & Train Colab → Chấm đối đầu & Đồng bộ C# → Pilot W08)

---

## 1. Bối cảnh & 4 Tiêu chí Chất lượng Sản phẩm (`TC1`–`TC4`)

Kết quả chẩn đoán bản `v0.9` (`phobert-v3-typeA`) tại [v4-real-data-inventory.md](file:///d:/DACN/JobShield/docs/research/v4-real-data-inventory.md) và [BASELINE_REPORT.md](file:///d:/DACN/JobShield/tests/evaluation/product-quality-v1/BASELINE_REPORT.md) cho thấy 3 nguyên nhân gốc khiến chất lượng thực tế chưa đạt:
- Ngưỡng cổng `tau_gate = 0,05` kết hợp cơ chế ép chọn `best_pair` khiến tin ngoài lề bị báo nhầm **31,4% (`11/35`)**.
- Mô hình cũ lấy chung `[CLS]` của cả cửa sổ 256 token cho từng câu, làm **32,0%** câu sạch nằm cạnh câu lừa bị tô vàng lan và **92,0%** ca có lời giải thích thừa.
- Đầu vào bị ghép tiền tố tiếng Anh nhân tạo (`"unknown unknown:"`) và dữ liệu `v3` thiếu mẫu dài tự nhiên (`92,8%` là mẫu mô phỏng ngắn, `0` mẫu ngoài lề).

Lõi AI `v4` được thiết kế để đạt trọn **4 tiêu chí chất lượng trên văn bản nguyên bản `raw_text`** (nguyên bài đăng hoặc nguyên đoạn hội thoại người dùng dán vào app):
1. **`TC1` — Ngoài miền tuyển dụng → `not_detected` (`FPR ≤ 5%`):** Tin tức, chat đời thường, mua bán/thuê trọ/chuyển khoản cá nhân sạch có từ nhạy cảm (*500k, STK, đặt cọc, Zalo, link, CCCD*). Tầng 1 đóng cứng phạm vi việc làm/kiếm tiền: các tin ngoài phạm vi này (kể cả lừa đảo giả công an, ngân hàng) đều trả `not_detected`.
2. **`TC2` — Tuyển dụng bình thường → `not_detected` (`FPR ≤ 5%`):** JD sạch, chat phỏng vấn nhiều lượt, câu phủ định phí, **câu hỏi ngược của ứng viên** (*"nhận lớp có phải đóng cọc không ạ?"*), chia sẻ màn hình live-coding/Google Meet, mở tài khoản lương do nhân viên tự giữ quyền.
3. **`TC3A` & `TC3B` — Phát hiện cao cả Lừa đảo rõ ràng lẫn Ẩn ý / Nối nhiều câu:** Phủ đủ 8 nhóm `G01`–`G08`, bắt được cách nói vòng vo (*"hỗ trợ chi phí bộ kit hoàn sau 3 tháng"*), chiêu rải 2–4 câu cách xa nhau, đoạn chat cắt khúc giữa không có chữ *"tuyển dụng"*, và viết tắt/không dấu/teencode.
4. **`TC4` — Tách câu sạch → Tô vàng đúng câu → Hiện đúng giải thích gọn:** Trong bài dài, chỉ tô vàng đúng câu trực tiếp mang nội dung/hành động rủi ro (không tô lan sang câu dẫn chuyện trung tính) và không gắn chồng mã giải thích thừa.

---

## 2. Đặc tả 5 Phần Kiến trúc Lõi AI `v4` (Đã chốt)

### Phần 1 — Đầu vào & Chia các ô câu `c1..cN` để tô vàng
- **Đồng bộ tách câu C# ↔ Python 1-1:** Giữ bộ tách câu ở C# ([LocalSentenceSplitter.cs](file:///d:/DACN/JobShield/backend/JobShield.Application/LocalSentenceSplitter.cs)) khớp từng ký tự với Python (`segment_splitter_v2.py`) thông qua bộ test đối chiếu chung (`splitter_parity_cases.json`). Bảo toàn 100% ký tự không khoảng trắng để khớp [SentencePreparation.cs](file:///d:/DACN/JobShield/backend/JobShield.Application/SentencePreparation.cs).
- **Hợp đồng dữ liệu sang Lõi AI:** [AiServiceClient.cs](file:///d:/DACN/JobShield/backend/JobShield.Infrastructure/AiServiceClient.cs) gửi kèm **nguyên văn `raw_text` (giữ nguyên dấu `\n`) + danh sách các ô `c1..cN` (`id, text, start, end`)** sang `POST /analyze`. Nếu gọi thẳng Python chỉ với `raw_text` (lúc train/eval), Python tự tách y hệt.
- **Loại bỏ nhãn vai nhân tạo & Không gọi Groq mặc định:** Bỏ hoàn toàn việc ghép `"unknown unknown:"` / `"posting recruiter:"` vào đầu câu; AI đọc trực tiếp tiếng Việt tự nhiên. Giữ [GroqSentenceClient.cs](file:///d:/DACN/JobShield/backend/JobShield.Infrastructure/GroqSentenceClient.cs) và [PiiRedactor.cs](file:///d:/DACN/JobShield/backend/JobShield.Application/PiiRedactor.cs) ở trạng thái tắt mặc định (`$0` chi phí runtime) để bảo toàn CI và các bài test bảo mật OWASP W07.
- **Độ mịn cắt ô `c1..cN`:** Cắt tại `\r\n`/`\n` và khoảng trắng ngay sau `.`, `!`, `?`, và dấu chấm phẩy `;`. **Không cắt mềm** theo độ dài ký tự (đến Chặng 3 sẽ mở trần mỗi câu API lên `10.000` ký tự để đọc trọn cả các đoạn viết liền không dấu câu nhờ cửa sổ trượt gối đầu ở Phần 2).
  - *Ngoại lệ không cắt dấu `.`:* số tiền/thập phân (`350.000`, `8.5`), số thứ tự đầu dòng/câu (`1.`, `2.`), từ viết tắt (`TP.`, `TNHH.`, `CP.`, `SĐT.`, `SDT.`, `P.`, `Q.`, `TX.`, `TT.`, `Mr.`, `Ms.`, `Mrs.`, `Dr.`, `ThS.`, `TS.`, `TH.`, `a/c.`, `đ/c.`), và bên trong URL/email.
  - Giao diện ([ResultTree.jsx](file:///d:/DACN/JobShield/frontend/src/ResultTree.jsx)) giữ nguyên: AI trả về ID câu nào thì tô `<mark>` thẳng câu đó.

### Phần 2 — "Bộ não ngôn ngữ" đọc tiếng Việt & Bài dài
- **Ghép dòng chảy bảo toàn ranh giới ô:** Tách từ / mã hóa riêng từng ô `c1..cN` để ghim cứng `[tok_start..tok_end]` không bao giờ bị xô lệch. Khi ghép lại thành dòng chảy cả bài:
  - Hai ô **cùng một dòng** trong `raw_text` → nối bằng khoảng trắng thường.
  - Hai ô **khác dòng** (giữa chúng có `\n` trong `raw_text`) → chèn token ngăn đoạn chuẩn (`</s>`) thay cho `\n` nhằm tránh lỗi `<unk>` làm vỡ từ đứng trước của `PhoBERT` và giữ rõ ranh giới lượt chat.
- **Đọc trọn 100% tới hết trần `10.000` ký tự:** Nếu vượt khổ đọc 1 lần (`256` token với `PhoBERT`, `512` token với `XLM-R`/`mDeBERTa-v3`), tự động chia thành các cửa sổ trượt gối đầu (~25% chồng lấn), gom chạy 1 batch tensor trên CPU và trung bình hóa mượt các token ở vùng chồng lấn — tuyệt đối không cắt bỏ khúc giữa văn bản.
- **Cổng cắm chung đua 4 mô hình (tất cả giấy phép MIT, RAM Docker `≤ 2,5 GB`):**
  1. `TF-IDF v4` (baseline 3 tầng tương đương)
  2. `vinai/phobert-base` (256 token + `VnCoreNLP`)
  3. `xlm-roberta-base` (512 token, không cần `VnCoreNLP`)
  4. `microsoft/mdeberta-v3-base` (512 token, không cần `VnCoreNLP`)
  → Chấm đối đầu cả chất lượng lẫn tốc độ/RAM trên Docker CPU để chọn bản thắng cuộc.

### Phần 3 — Tách ý từng câu & Nối ngữ cảnh toàn bài
- **`Self-Attentive Span Pooling`:** Mỗi ô `c_i` chỉ gom các token nằm đúng trong ranh giới `[tok_start..tok_end]` của riêng nó, tự nhấn mạnh từ khóa cốt lõi trong câu đó.
- **`Cross-Segment Attention` + Van bảo vệ ý gốc (`Gated Residual`):** 1–2 lớp liên kết nhẹ cho toàn bộ các ô `c1..cN` của cả bài (kể cả khác cửa sổ trượt) trao đổi ngữ cảnh để hiểu mạch hỏi–đáp và chiêu rải nhiều câu, nhưng giữ biểu diễn gốc của `c_i` làm trụ cột chống tô vàng lan. Khi một chiêu trải qua nhiều câu, chỉ tô câu trực tiếp mang nội dung/hành động rủi ro, không tô câu dẫn chuyện trung tính.
- **`Attention MIL Pooling`:** Gom biểu diễn toàn bài theo độ đáng chú ý riêng cho từng đầu ra, tránh bị 20+ câu sạch làm loãng và mượt hơn phép `max` thô.

### Phần 4 — Phán quyết 3 tầng & Lọc gọn lời giải thích
1. **Tầng 1 (`Domain Head`):** Đóng cứng phạm vi việc làm / tuyển dụng / cộng tác viên / giao nhiệm vụ kiếm tiền (bao gồm đoạn chat cắt khúc giữa không có chữ *"tuyển dụng"*). Nếu `p_domain < tau_domain` → dừng ngay, trả về `not_detected` (kể cả lừa đảo ngân hàng/công an giả).
2. **Tầng 2 (`DocCode Head`):** Chấm 8 mã `G01`–`G08` trên toàn bài với ngưỡng riêng `tau_doc[k]`. Không mã nào đạt → dừng ngay, trả về `not_detected` (xóa bỏ vĩnh viễn `tau_gate = 0,05` và `best_pair`). Nếu mã qua Tầng 2 nhưng xuống Tầng 3 không có câu nào đạt mức sàn `tau_seg_floor` → hủy mã đó để giữ bất biến `suspicious ⇔ findings không rỗng và mọi mã có ≥ 1 câu bằng chứng` (`0%` lỗi `502` với Backend C#).
3. **Tầng 3 (`SegmentEvidence Head`):** Điểm bằng chứng $p^{\text{final}}_{i,k} = p^{\text{doc}}_k \cdot p^{\text{seg}}_{i,k} \ge \tau_{\text{seg}}[k]$ (hoặc câu cao nhất $\ge \tau_{\text{seg\_floor}}$).
   - **Quy tắc lọc gọn mã:** Trên **cùng 1 câu**, ưu tiên giữ **1 mã cao nhất**; tuyệt đối không gắn chồng `G08` lên câu đã có `G01`–`G07`; chỉ mở mã thứ 2 trên cùng 1 câu khi cả hai đều thuộc `G01`–`G07` và cùng đạt điểm rất cao (`≥ 0,80`, chênh lệch `≤ 0,10`). Các câu khác nhau mang chiêu khác nhau vẫn hiện đủ mã.

### Phần 5 — Cơ chế dạy máy học & Khóa ngưỡng
- **Schema đầu vào Train tối giản (3 trường):** `raw_text`, `domain_label` (`"recruitment"` | `"ood"`), `evidence_spans: [{code, start, end, text}]` (tự động đối chiếu tọa độ sang nhãn từng câu khi tiền xử lý).
- **Hàm học 3 tầng cân bằng độ hiếm:** Phạt nặng hơn khi bỏ sót câu bằng chứng hiếm trong bài dài và mã ít mẫu; với mẫu `ood`, dạy Tầng 1 = `0`, Tầng 2 = `0` và mask tắt Tầng 3 để không học nhiễu.
- **Biến hóa chữ lúc học (*Online Augmentation*):** Sau khi đã xác định nhãn câu, trộn ngẫu nhiên `15–20%` lượt đọc thành dạng bỏ dấu tiếng Việt / viết tắt chat / biến đổi định dạng tiền; tắt hoàn toàn trên `validation`, `test` và runtime.
- **Hiệu chuẩn & Khóa ngưỡng (`thresholds.json`) trên `validation`:** Dùng *Temperature Scaling* làm dịu xác suất, sau đó quét tìm bộ ngưỡng theo nguyên tắc **ưu tiên không báo oan trước**: khóa cứng trần `FPR ≤ 5%` cho cả Tin ngoài lề (`TC1`) lẫn Tuyển dụng sạch (`TC2`), rồi tối đa hóa Recall lừa đảo và độ khớp câu tô vàng.
- **Đối chứng `TF-IDF v4`:** Dựng theo đúng 3 tầng tương đương (Domain → DocCode → Segment + cùng bộ giải mã gọn mã & khóa ngưỡng) để so sánh công bằng với 3 mô hình neural.

---

## 3. Mô phỏng Xuyên suốt (Train → Gói Model → Ứng dụng)

Theo dõi 3 ví dụ thực tế:
- **X *(Ngoài lề nhạy cảm)*:** `"Mai chuyển cọc phòng trọ 2 triệu vào STK 1903xxx cho bác chủ nhà nhé."`
- **Y *(Tuyển dụng sạch — ứng viên hỏi ngược)*:** `"Ứng viên: Nhận lớp gia sư có phải đóng cọc 500k không chị?\nHR: Trung tâm không thu phí nhận lớp em nhé."`
- **Z *(Lừa đảo nhiều câu & dấu `;`)*:** `"HR: Tuyển CTV nhập liệu tại nhà.\nHR: Lương nhận theo ngày; em đóng trước 300.000đ phí kích hoạt mã CTV, xong ca đầu hoàn lại."`

### Bảng 1 — Giai đoạn Dạy máy & Khóa ngưỡng (`Train` → `Validation` → Xuất Gói Model)

| Bước | Đầu vào | Xử lý bên trong | Kết quả trên X, Y, Z |
| :--- | :--- | :--- | :--- |
| **T1. Đọc `Dataset v4`** | `raw_text`, `domain_label`, `evidence_spans` | Đọc nguyên văn bản tự nhiên, không tiền tố nhân tạo | X: `ood`, `[]`; Y: `recruitment`, `[]`; Z: `recruitment`, `[G01: "em đóng trước 300.000đ..."]` |
| **T2. Tự cắt ô & gán nhãn** | `raw_text` + `evidence_spans` | Cắt tại `\n`, `. ! ?`, `;` (trừ ngoại lệ), đối chiếu `start..end` | Z tách thành `c1` (`0`), `c2` vế lương (`0`), `c3` vế đóng 300k (`G01=1`) |
| **T3. Biến hóa & Đọc dòng chảy** | Các ô `c1..cN` + vị trí `\n` | Trộn 15–20% không dấu/viết tắt; nối cùng dòng bằng cách, `\n` bằng `</s>`; trượt gối đầu hết 10.000 ký tự | Y không bị `<unk>`; Z giữ cứng `c2` và `c3` tách biệt token |
| **T4. Span + Van ngữ cảnh + MIL** | Vector token + ranh giới `c1..cN` | Span pooling từng ô → Cross-Segment + Gated Residual → Attention MIL | Ở Y, câu hỏi thấy `Ứng viên:` + câu đáp `HR:`; ở Z, `c2` không bị `c3` lây nhãn |
| **T5. Loss 3 tầng** | 3 đầu ra vs nhãn chuẩn | Phạt cân bằng độ hiếm; mẫu `ood` chỉ dạy Tầng 1 & 2 = `0` | X ép Tầng 1→0; Y bật Tầng 1 nhưng Tầng 2→0; Z bật `G01` ở Tầng 2 & `c3` ở Tầng 3 |
| **T6. Khóa ngưỡng & Đóng gói** | Mô hình + `validation.jsonl` | Temperature Scaling + tìm ngưỡng khóa cứng `FPR ≤ 5%` cho `TC1` & `TC2` | Xuất `checkpoint/`, `model_meta.json`, `thresholds.json` vào `JobShield/models/v4/` |

### Bảng 2 — Giai đoạn Chạy thật trong Ứng dụng (Desktop/Docker CPU, `$0` API ngoài)

| Trạm | Xử lý | Ví dụ X | Ví dụ Y | Ví dụ Z |
| :--- | :--- | :--- | :--- | :--- |
| **1. Web (`App.jsx`)** | Gửi `POST /api/analyze { text }` | Gửi câu cọc trọ | Gửi chat 2 dòng có `\n` | Gửi chat có `\n` và `;` |
| **2. Backend C#** | Tách `c1..cN` đồng bộ 1-1 Python; gửi `raw_text` + tọa độ | `c1` + `raw_text` | `c1`, `c2` + `raw_text` | `c1`, `c2` (lương), `c3` (300k) |
| **3. AI — Đọc & Rút ý** | Nối `</s>` ở `\n`, trượt tới 10.000 ký tự, Span + Van ngữ cảnh | Thấy *"cọc 2 triệu"* gắn *"phòng trọ"* | Thấy *"cọc 500k"* là câu hỏi + HR phủ định | Tách rạch ròi `c2` sạch và `c3` đòi phí |
| **4. AI — 3 tầng & Lọc gọn** | Áp `thresholds.json`, hủy mã rỗng, gọn 1 mã chính/câu | **Dừng ở Tầng 1** → `not_detected` | **Dừng ở Tầng 2** → `not_detected` | Tầng 1+2 bật `G01` → Tầng 3 chọn **`c3`** |
| **5. Backend C#** | Ghép `RecruitmentScenarios.json` | Nhãn sạch, rỗng | Nhãn sạch, rỗng | Nhãn `suspicious`, 1 bộ giải thích `G01` |
| **6. Giao diện (`ResultTree.jsx`)** | Tô `<mark>` đúng ID trả về + hiện ghim giải thích | Chưa phát hiện, nền trắng | Chưa phát hiện, không báo oan | **Chỉ tô vàng `c3`**, hiện 1 ghim `G01` |

---

## 4. Lộ trình 4 Chặng `Data-First` (Đã chốt)

1. **Chặng 1 — Xây trọn 100% `Dataset v4` (`D:/DACN/data/v4/`):**
   - Thực hiện theo đặc tả [v4-dataset-spec.md](file:///d:/DACN/JobShield/docs/research/v4-dataset-spec.md): ~1.900–2.100 mẫu (`train` ~1.600 lai 2 lớp có kiểm soát, `val` ~150 và `test / product-quality-v2` ~150 dùng 100% nguồn thật trực tiếp), ẩn danh PII dạng tự nhiên, khóa riêng `test-v3-64`, rà mù 2 AI đo Cohen's kappa và phân xử hết ca bất đồng.
2. **Chặng 2 — Viết trọn bộ Lõi AI `v4` bên Python (`services/ai/`) & Train trên Colab T4:**
   - Viết `tests/evaluation/splitter_parity_cases.json` + `services/ai/segment_splitter_v2.py` (không cắt mềm).
   - Viết `services/ai/preprocessing_v4.py` + `services/ai/modeling_v4.py` + `services/ai/tests/test_v4_core.py` (kiểm thử trực tiếp trên dữ liệu thật `Dataset v4`).
   - Viết `services/ai/tfidf_v4.py` + **3 Notebook Colab riêng** (`train_phobert_v4_colab.ipynb`, `train_xlmr_v4_colab.ipynb`, `train_mdeberta_v4_colab.ipynb`) cùng nạp chung 1 gói `jobshield-v4-bundle.zip` → Huấn luyện & khóa ngưỡng `FPR ≤ 5%`.
3. **Chặng 3 — Chấm đối đầu & Đồng bộ vào App C#:**
   - Chấm đối đầu (`v3` vs `TF-IDF v4` vs `PhoBERT v4` vs `XLM-R v4` vs `mDeBERTa v4`) trên `test v4 (product-quality-v2)` + `test-v3-64` + đo CPU/RAM Docker.
   - Đồng bộ quy tắc tách câu sang [LocalSentenceSplitter.cs](file:///d:/DACN/JobShield/backend/JobShield.Application/LocalSentenceSplitter.cs) & [LocalSentenceSplitterTests.cs](file:///d:/DACN/JobShield/backend/JobShield.Tests/LocalSentenceSplitterTests.cs) qua `splitter_parity_cases.json`; cập nhật [AiServiceClient.cs](file:///d:/DACN/JobShield/backend/JobShield.Infrastructure/AiServiceClient.cs) gửi kèm `raw_text`, mở trần câu [main.py](file:///d:/DACN/JobShield/services/ai/main.py) lên `10.000` ký tự và tích hợp mô hình thắng cuộc.
4. **Chặng 4 — Thực hiện Pilot Trước–Sau W08 (hạn `04/12/2026`), bảng chi phí 100/1.000/10.000 người dùng, sổ tay sự cố 1 trang, viết lại [JobShield_BaoCao.docx](file:///d:/DACN/documents/BaoCao/JobShield_BaoCao.docx).**

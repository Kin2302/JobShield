# Kiểm kê kho dữ liệu thật hiện có cho Dataset v4 (kiến trúc PA3)

**Ngày kiểm kê:** 28/11/2026  
**Mục tiêu:** Đánh giá thực chất lượng dữ liệu thật (loại bỏ hoàn toàn `simulated_from_real` và tách riêng văn tường thuật báo chí ngôi thứ 3) để chuẩn bị xây dựng Dataset v4 cho kiến trúc đọc toàn văn **PA3** (nhận diện lừa đảo + trích câu bằng chứng + lọc ngoài miền OOD).

---

## 1. Bóc tách thực tế `D:/DACN/data/v3/`

Khi phân tách theo `origin` trong `D:/DACN/data/v3/provenance.jsonl`:

| Tập | Tổng mẫu | Dương (`real`) | Dương (`real_quoted_excerpt`) | Dương (`simulated_from_real`) | Âm (`hard_negative_real`) | Âm (`hard_negative_curated`) | Âm (`simulated_from_real`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `train.jsonl` | 1.035 | **33** | 1 *(1/1 ngôi thứ 3)* | **436** | 346 | 216 | 3 |
| `validation.jsonl` | 69 | **29** | 7 *(5/7 ngôi thứ 3)* | 0 | 33 | 0 | 0 |
| `test.jsonl` | 64 | **24** | 9 *(5/9 ngôi thứ 3)* | 0 | 31 | 0 | 0 |
| `negative_holdout.jsonl` | 55 | 1 | 0 | 0 | 54 | 0 | 0 |

### Phân bố theo từng nhóm hành vi `G01`–`G08` trên các tập v3

| Mã nhóm | `train` (`real` / `quoted` / `sim`) | `validation` (`real` / `quoted`) | `test` (`real` / `quoted`) | Tổng mẫu `real` trực tiếp toàn v3 |
| --- | --- | --- | --- | ---: |
| **G01** | **4** / 0 / 60 | 19 / 0 | 10 / 3 | **33** |
| **G02** | **9** / 0 / 79 | 4 / 0 | 9 / 0 | **22** |
| **G03** | **0** / 0 / 51 | 1 / 3 | 0 / 2 | **1** |
| **G04** | **0** / 1 / 62 | 0 / 3 | 0 / 3 | **0** |
| **G05** | **1** / 1 / 55 | 2 / 1 | 1 / 1 | **4** |
| **G06** | **0** / 0 / 55 | 1 / 1 | 0 / 2 | **1** |
| **G07** | **0** / 0 / 54 | 0 / 2 | 1 / 2 | **1** |
| **G08** | **20** / 0 / 84 | 2 / 0 | 4 / 0 | **26** |

> [!IMPORTANT]
> **Kết luận từ bảng trên:** Nếu bỏ toàn bộ `436` mẫu `simulated_from_real` trong `train`, hiện tại `train` chỉ còn **33 mẫu dương `real` trực tiếp**, trong đó **4 nhóm `G03`, `G04`, `G06`, `G07` đều bằng `0`**. Không thể bỏ dữ liệu giả lập nếu chưa bổ sung nguồn thật mới tương ứng.

---

## 2. Kiểm kê các nguồn chưa đưa vào `v3` trong `D:/DACN/datasets/` và `D:/DACN/data/`

| Nguồn | Tổng dòng | Đã có trong `v3` | Chưa vào `v3` | Trạng thái & khả năng tận dụng cho `v4` |
| --- | ---: | ---: | ---: | --- |
| `supplement-01..12` (`datasets/raw/jobshield-v03-initial/`) | 92 | 77 | **15** | Cả 15 mẫu chưa vào đều có nhãn `not_detected` hoặc nằm ở `review-queue` (chưa có nhãn `suspicious` mới nào bị bỏ sót). |
| `real-source-w04/candidates.jsonl` | 39 | 3 | **36** | Chủ yếu tin tuyển dụng bình thường (`not_detected`) hoặc bị loại theo phạm vi taxi/đối tác; 1 số mẫu dương đang ở trạng thái chờ bằng chứng nguồn. |
| `real-source-w04/training-candidates-sms.jsonl` | 5 | 1 | **4** | 4 tin SMS bổ sung, cần đối chiếu bản gốc và gán nhãn theo Codebook v3. |
| `scamradar-review-v02` & `labels-scamradar-additions.jsonl` | 31 | — | **27–31** | Dữ liệu từ ScamRadar; chỉ dùng nội bộ sau khi rà quyền sử dụng và kiểm trùng `split_group_id`. |
| `VNPhish` (`datasets/raw/VNPhish/data/`) | 2.097 | một phần âm/mô phỏng | phần lớn chưa dùng | Có chứa hội thoại/SMS tiếng Việt; phần lớn thuộc lừa đảo tài chính/giả danh nói chung, có thể lọc dùng cho **Near-OOD** hoặc rà tách riêng tin tuyển dụng. |
| `legacy-v2/pending-source-review.jsonl` | 17 (12 train + 5 test) | 0 | **17** | Đang chờ xác nhận nguồn gốc trước khi dùng. |

---

## 3. Khoảng thiếu hụt dữ liệu thật cần bổ sung cho Dataset v4 (kiến trúc PA3)

Để thay thế hoàn toàn `436` mẫu `simulated_from_real` rập khuôn và huấn luyện được mô hình **PA3** (đọc toàn văn + trích bằng chứng + lọc ngoài miền OOD), `train` + `validation` + `test` v4 cần bổ sung các khối dữ liệu thật sau:

| Nhóm dữ liệu | Mục tiêu tối thiểu cho `v4` (`train` + `val/test`) | Hiện có (`real` trực tiếp trong `v3`) | Cần bổ sung mới | Ưu tiên nguồn thu |
| --- | ---: | ---: | ---: | --- |
| **G01** (`upfront_fee`) | ≥ 70 | 33 | **~37+** | Tin gia sư, shipper, CTV đóng phí hồ sơ/đồng phục/ký quỹ (ưu tiên câu ẩn ý *"hỗ trợ chi phí bộ kit hoàn sau 3 tháng"*). |
| **G02** (`task_advance`) | ≥ 70 | 22 | **~48+** | Ảnh chụp/đoạn chat làm nhiệm vụ ứng vốn, hoàn tiền, lỗi giao dịch bắt nạp thêm phí giải ngân. |
| **G03** (`loan_or_package`) | ≥ 45 | **1** | **~44+** | Tin/chat ép mua gói khởi nghiệp, nhập hàng, hoặc dẫn dụ đứng tên vay trên app tài chính. |
| **G04** (`credential_ekyc`) | ≥ 45 | **0** | **~45+** | Đoạn chat đòi OTP, mật khẩu, gửi CCCD + ảnh/video quay mặt qua Telegram/Zalo trước phỏng vấn. |
| **G05** (`account_mule`) | ≥ 45 | **4** | **~41+** | Tin/chat tuyển mở/thuê tài khoản ngân hàng, nhận chuyển tiền hộ. |
| **G06** (`device_control`) | ≥ 45 | **1** | **~44+** | Đoạn chat gửi file `.apk`/link tải app chấm công lạ, đòi bật chia sẻ màn hình mở app bank hoặc cài UltraViewer/AnyDesk. |
| **G07** (`coercion_extortion`) | ≥ 40 | **1** | **~39+** | Đoạn chat/tin đòi giữ CCCD gốc/điện thoại, đòi ảnh nhạy cảm khám sức khỏe online, đe dọa. |
| **G08** (`early_task_lure`) | ≥ 60 | 26 | **~34+** | Tin tuyển like/follow/review nhận tiền theo lượt; lời mời việc online mơ hồ 300k–1tr/ngày kéo Zalo/Telegram. |
| **Âm khó tuyển dụng (câu hỏi ngược, phủ định, JD sạch nhiều lượt)** | ≥ 450 | ~410 (`hard_negative_real`) | **~40–60** | Bổ sung mạnh **hội thoại tuyển dụng sạch nhiều lượt (`message`)** và **câu hỏi ngược của ứng viên** (*"có cần đóng cọc không ạ?"*) vì `v3` đang lệch nặng sang `posting`. |
| **Ngoài miền tuyển dụng (OOD sạch cho `Domain Head`)** | ≥ 400 | **0** | **~400+** | Tin tức nguồn mở MIT/Apache-2.0 (`VNTC`, `NamSyntax/vietnamese-news-classification`), chat đời thường, giao dịch mua bán cá nhân có từ nhạy cảm (*500k, STK, Zalo, link*). |
| **Thay thế mẫu tường thuật báo chí trong `val`/`test`** | 0 mẫu ngôi thứ 3 | đang có 11 mẫu (`val` 5 + `test` 5 + `train` 1) | thay thế bằng mẫu tin/chat trực tiếp | Đảm bảo 100% tập đánh giá phản ánh đúng đầu vào người dùng dán vào app. |

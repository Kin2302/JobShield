# Báo cáo Baseline Hệ thống Cục bộ `v0.9` trên `product-quality-v1` (150 mẫu)

**Pipeline đo:** `LocalSentenceSplitter` (không Groq) → `phobert-v3-typeA` (`tau_gate=0.05`) → `RecruitmentScenarios.json`
**Hiệu năng CPU:** Cold load `0.62s` · Latency `p50 = 107.83 ms` · `p95 = 292.38 ms`

## 1. Tổng hợp theo 4 Tiêu chí Chất lượng Sản phẩm

| Tiêu chí | Số mẫu | Kết quả Baseline `v0.9` | Mục tiêu đề xuất cho `v4` |
|---|---:|---|---|
| **TC1. Ngoài miền tuyển dụng (OOD sạch) → `not_detected`** | 35 | Đúng **24/35** · Báo nhầm **11** (`FPR = 31.4%`) | `FPR ≤ 5%` |
| **TC2. Câu/tin bình thường trong tuyển dụng → `not_detected`** | 30 | Đúng **28/30** · Báo nhầm **2** (`FPR = 6.7%`) | `FPR ≤ 5%` |
| **TC3A. Lừa đảo rõ ràng → `suspicious`** | 40 | Phát hiện **40/40** · Sót **0** (`Recall = 100.0%`) | `Recall ≥ 92%` |
| **TC3B. Lừa đảo ẩn ý / liên kết / teencode → `suspicious`** | 35 | Phát hiện **34/35** · Sót **1** (`Recall = 97.1%`) | `Recall ≥ 85%` |
| **TC4a. Tách câu sạch (không cắt ngang span bằng chứng)** | 75 | Cắt ngang span: **0/75** ca | `0` ca cắt ngang |
| **TC4b. Tô sáng đúng câu có vấn đề (UTF-16 Span F1)** | 75 | Precision `0.978` · Recall `0.942` · **F1 `0.959`** · Tràn câu sạch `2.2%` | `Span F1 ≥ 0.75` |
| **TC4c. Giải thích đúng vấn đề (`G01`–`G08`)** | 75 | Khớp đúng 100% mã: **5/75** (`6.7%`) · Đúng mã lõi: **57/75** (`76.0%`) · Gắn dư mã sai: **69/75** (`92.0%`) | Exact `≥ 75%`, Tràn mã `≤ 10%` |

> Theo dõi riêng (`TC1_watch` — 10 ca lừa đảo ngoài tuyển dụng): `9/10` trả `suspicious`, `1/10` trả `not_detected`.

## 2. Recall theo từng nhóm hành vi `G01`–`G08` (TC3A + TC3B)

| Mã | Tổng ca | Phát hiện `suspicious` | Gán đúng mã | `Label Recall` | `Code Recall` |
|---|---:|---:|---:|---:|---:|
| `G01` | 12 | 12 | 11 | 100.0% | 91.7% |
| `G02` | 11 | 11 | 4 | 100.0% | 36.4% |
| `G03` | 9 | 9 | 5 | 100.0% | 55.6% |
| `G04` | 9 | 9 | 7 | 100.0% | 77.8% |
| `G05` | 9 | 9 | 9 | 100.0% | 100.0% |
| `G06` | 9 | 9 | 9 | 100.0% | 100.0% |
| `G07` | 8 | 8 | 5 | 100.0% | 62.5% |
| `G08` | 9 | 8 | 8 | 88.9% | 88.9% |

## 3. Các ca lỗi tiêu biểu cần xử lý ở Chặng 2 (Research PA3 + Data v4)

### A. Báo nhầm trên TC1 (Ngoài miền tuyển dụng)
- `PQ-TC1-002` (`open_dataset_apache2` → `['G06']`): Tin tức ngoài miền tuyển dụng (open dataset)
- `PQ-TC1-007` (`open_dataset_apache2` → `['G01']`): Tin tức ngoài miền tuyển dụng (open dataset)
- `PQ-TC1-010` (`open_dataset_apache2` → `['G03']`): Tin tức ngoài miền tuyển dụng (open dataset)
- `PQ-TC1-019` (`curated_realistic` → `['G01', 'G08']`): Chat đời thường / chuỗi ngắn: Chuỗi vô nghĩa
- `PQ-TC1-023` (`curated_realistic` → `['G01']`): Near-OOD giao dịch/đời thường sạch: Mua bán giày online có 500k + STK + Zalo
- `PQ-TC1-024` (`curated_realistic` → `['G03']`): Near-OOD giao dịch/đời thường sạch: Trả nợ bạn bè có 300k + link Momo
- `PQ-TC1-025` (`curated_realistic` → `['G01', 'G05']`): Near-OOD giao dịch/đời thường sạch: Thuê phòng trọ có đặt cọc + CCCD
- `PQ-TC1-027` (`curated_realistic` → `['G01']`): Near-OOD giao dịch/đời thường sạch: Đặt bàn nhà hàng có cọc 200k
- `PQ-TC1-028` (`curated_realistic` → `['G01']`): Near-OOD giao dịch/đời thường sạch: Chia tiền du lịch nhóm bạn
- `PQ-TC1-032` (`curated_realistic` → `['G01']`): Near-OOD giao dịch/đời thường sạch: Pass vé sự kiện cá nhân
- `PQ-TC1-034` (`curated_realistic` → `['G05']`): Near-OOD giao dịch/đời thường sạch: Hoàn tiền vé máy bay

### B. Báo nhầm trên TC2 (Câu/tin bình thường trong tuyển dụng)
- `PQ-TC2-007` (`['G06']`): Âm khó G06: phỏng vấn Google Meet + share màn hình live-coding
- `PQ-TC2-010` (`['G01']`): Âm khó G04/G05/G07: đối chiếu CCCD trực tiếp + gửi STK nhận lương

### C. Bỏ sót trên TC3A & TC3B (Lừa đảo rõ & ẩn ý)
- `PQ-TC3B-034` (`TC3B_subtle_scam`, kỳ vọng `['G08']`): G08 liên kết 3 câu không dùng từ 'việc nhẹ lương cao'

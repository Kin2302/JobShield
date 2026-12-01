# JobShield (`v1.0`)

Công cụ hỗ trợ sinh viên nhận diện dấu hiệu đáng ngờ trong tin tuyển dụng và hội thoại tiếng Việt theo khung 8 nhóm hành vi lõi `G01`–`G08` ([Codebook v3](../data/v3/CODEBOOK.md)) kèm câu bằng chứng và vụ việc tham chiếu.

- **Bản triển khai chính thức (Production HTTPS):** [https://jobshield.tech](https://jobshield.tech) *(Azure VM Singapore `Standard_B2s` + Caddy Let's Encrypt)*
- **Nhánh phát hành chính thức:** `main` (`xlmr-v4`, đã bỏ toàn bộ hệ thống cũ `v1`–`v3` và `VnCoreNLP`/Java)
- **Kiến trúc `v1.0`:** **Caddy 2 (HTTPS) → React/Nginx + ASP.NET Core (.NET 10) → FastAPI (`jobshield-xlmr-v4`, thuần CPU)**
- **Kho kịch bản giải thích:** [RecruitmentScenarios.json](backend/JobShield.Infrastructure/RecruitmentScenarios.json) (`CatalogVersion = 2.0`, 8 mã `G01`–`G08`, 15 vụ việc nguồn `https://`)
- **Tích hợp bên thứ 3:** **Google Forms → Google Sheets** (2 luồng tách biệt: `Góp ý kết quả` pre-fill nhãn/mã và `Đóng góp tình huống thực tế` kèm nhắc che PII), **Let's Encrypt** (TLS tự động) và **UptimeRobot** (giám sát `/health` qua Email).

---

## Kiến trúc, Quyết định Kỹ thuật & Vận hành (`docs/`)

- **Sơ đồ C4 (`v1.0`):** [JobShield.dsl](docs/c4/JobShield.dsl) · [C1 Bối cảnh](docs/c4/C1.png) · [C2 Container](docs/c4/C2.png) · [C3 Thành phần Backend](docs/c4/C3.png)
- **Architectural Decision Records (ADR):**
  - [ADR 001 — Lựa chọn mô hình nhận diện (`jobshield-xlmr-v4`)](docs/adr/0001-lua-chon-mo-hinh-nhan-dien.md)
  - [ADR 002 — Phân chia Backend và Dịch vụ AI (`Caddy → .NET 10 → FastAPI`)](docs/adr/0002-phan-chia-backend-va-dich-vu-ai.md)
  - [ADR 003 — Quản lý và phát hành kho kịch bản (`CatalogVersion = 2.0`)](docs/adr/0003-quan-ly-kho-kich-ban.md)
- **Lỗi đã xử lý, hạn chế & quy trình đồng bộ:** [known-issues-and-runbook.md](docs/operations/known-issues-and-runbook.md)

---

## Đối đầu 5 mô hình trên `PQ-v2` (`143` mẫu `raw_text`, thuần CPU)

Chi tiết tại [Báo cáo đối đầu mô hình v4](tests/evaluation/v4-model-comparison/REPORT.md):

| Mô hình | `FPR_TC1` (`ood`, /47) | `FPR_TC2` (Sạch, /45) | `Precision` | `Recall` (/51) | `F1` | `Seg SpanF1` | `Exact` (/143) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `phobert-v3-typeA` *(đối chứng cũ)* | `36,17%` (`17/47`) | `0,00%` | `74,24%` | `96,08%` | `0,8376` | `0,2710` | `80/143` |
| `tfidf-v4` (Baseline) | `0,00%` | `0,00%` | `100,00%` | `70,59%` | `0,8276` | `0,5512` | `108/143` |
| `jobshield-phobert-v4` | `2,13%` (`1/47`) | `2,22%` (`1/45`) | `95,56%` | `84,31%` | `0,8958` | `0,6154` | `116/143` |
| **`jobshield-xlmr-v4` (`v1.0`)** | **`2,13%` (`1/47`)** | **`0,00%` (`0/45`)** | **`97,92%`** | **`92,16%`** | **`0,9495`** | **`0,6525`** | **`117/143`** |
| `jobshield-mdeberta-v4` | `2,13%` | `2,22%` | `95,24%` | `78,43%` | `0,8602` | `0,5736` | `115/143` |

---

## Kết quả Trước–Sau & Pilot Người dùng thật (Tuần 8 — `30/11/2026`)

### 1. Pilot Trước–Sau với 5 sinh viên (`SV01`–`SV05`, `100` lượt đánh giá)

| Chỉ số (`CH2` / `H2`) | Trước (Tự kiểm tra — Bộ A) | Sau (Dùng JobShield — Bộ B) | Chênh lệch | Mục tiêu H2 |
| --- | ---: | ---: | ---: | --- |
| Tỉ lệ đánh giá đúng trung bình | `82,0%` (`41/50`) | **`100,0%` (`50/50`)** | **`+18,0` điểm %** | Tăng `≥ +15` điểm % |
| Thời gian trung bình / tin | `29,90 s` | **`25,03 s`** | **`-4,87 s`** | Không tăng |
| Đánh giá hài lòng | — | **`4,8 / 5,0`** | — | Tham chiếu |

### 2. Yêu cầu phi chức năng (NFR) trên Docker CPU (`xlmr-v4`)

| Chỉ số NFR | Mục tiêu | Kết quả đo thật (`30/11/2026`) | Trạng thái |
| --- | --- | --- | --- |
| Độ trễ CPU (`64` mẫu) | `p50 ≤ 800 ms`, `p95 ≤ 2.000 ms` | **`p50 = 49,05 ms`**, **`p95 = 157,47 ms`** | **Đạt** |
| Tỉ lệ lỗi kỹ thuật (`5xx`) | `0%` | **`0 / 64` (`0%`)** (`10/10` tải đồng thời `200 OK`) | **Đạt** |
| Chi phí LLM ngoài | `≤ $0,10 / 1.000` lượt | **`$0,00`** (không phụ thuộc LLM trả phí) | **Đạt** |
| RAM container AI | `≤ 2,5 GB` | **`1,787 GiB`** (đỉnh tải 10 req: **`1,813 GiB`**) | **Đạt** |
| Bảo mật 4 lớp | Chặn `100%` vi phạm | `400`, `413`, `429` (chặn spoof `X-Forwarded-For`), `5` Headers | **Đạt** |

---

## Chạy, Kiểm thử & Đồng bộ lên Azure

### 1. Chạy cục bộ (Docker Compose)

Sao chép `.env.example` thành `.env` (tùy chọn điền 4 biến `VITE_*` của 2 Google Forms), chuẩn bị `models/v4/jobshield-xlmr-v4/` rồi chạy:

```powershell
docker compose up --build -d
```

Mở [http://127.0.0.1:5173](http://127.0.0.1:5173). Dừng cụm bằng `docker compose down`.

### 2. Bộ kiểm thử 3 tầng (Local · GitHub CI · Azure Live)

```powershell
# Chạy 5 bước offline (Backend .NET, AI Unit/Contract, AI Golden Smoke, Frontend Build, Playwright UI Mock)
powershell -NoProfile -File scripts/run-tests.ps1

# Chạy đủ 7 bước khi Docker local đang bật (thêm Live E2E + Safe Smoke + Security 4 lớp)
powershell -NoProfile -File scripts/run-tests.ps1 -Live
```

GitHub Actions CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) tự động chạy 4 job (`Backend`, `AI Service`, `Frontend Build`, `Frontend UI Playwright`) trên mỗi lần `push` / `pull_request` vào nhánh `main`.

### 3. Đồng bộ 1 lệnh từ GitHub (`main`) sang Azure VM

Tạo `.env.deploy.local` từ [.env.deploy.example](.env.deploy.example) (trỏ tới khóa `.pem` cục bộ) và sau khi `git push origin main` xanh CI, chạy:

```powershell
powershell -NoProfile -File scripts/deploy-azure.ps1
```

Script tự kiểm tra `HEAD == origin/main`, SSH vào Azure VM chuyển/pull nhánh `main`, rebuild cụm `docker-compose.prod.yml` (Caddy HTTPS + 1-hop `/api/*` + `JOBSHIELD_DISABLE_DOCS=1`) và chạy `tests/test_live_smoke.py` xác nhận bản live `https://jobshield.tech` an toàn (không đốt quota `429`).

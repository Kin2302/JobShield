# JobShield (`v1.0`)

Công cụ hỗ trợ sinh viên nhận diện dấu hiệu đáng ngờ trong tin tuyển dụng và hội thoại tiếng Việt theo khung 8 nhóm hành vi lõi `G01`–`G08` ([Codebook v3](../data/v3/CODEBOOK.md)) kèm câu bằng chứng và vụ việc tham chiếu.

- **Bản triển khai chính thức (Production HTTPS):** [https://jobshield.tech](https://jobshield.tech) *(Azure VM Singapore `Standard_B2s` + Caddy Let's Encrypt)*
- **Kiến trúc `v1.0`:** **Caddy 2 (HTTPS) → React/Nginx + ASP.NET Core (.NET 10) → FastAPI (`jobshield-xlmr-v4`, thuần CPU không cần Java/`VnCoreNLP`)**
- **Kho kịch bản giải thích:** [RecruitmentScenarios.json](backend/JobShield.Infrastructure/RecruitmentScenarios.json) (`CatalogVersion = 2.0`, 8 mã `G01`–`G08`, 15 vụ việc nguồn `https://`)

---

## Kiến trúc & Quyết định Kỹ thuật (`docs/`)

- **Sơ đồ C4 (`v1.0`):** [JobShield.dsl](docs/c4/JobShield.dsl) · [C1 Bối cảnh](docs/c4/C1.png) · [C2 Container](docs/c4/C2.png) · [C3 Thành phần Backend](docs/c4/C3.png)
- **Architectural Decision Records (ADR):**
  - [ADR 001 — Lựa chọn mô hình nhận diện (`jobshield-xlmr-v4`)](docs/adr/0001-lua-chon-mo-hinh-nhan-dien.md)
  - [ADR 002 — Phân chia Backend và Dịch vụ AI (`Caddy → .NET 10 → FastAPI`)](docs/adr/0002-phan-chia-backend-va-dich-vu-ai.md)
  - [ADR 003 — Quản lý và phát hành kho kịch bản (`CatalogVersion = 2.0`)](docs/adr/0003-quan-ly-kho-kich-ban.md)

---

## Tiến trình Nghiên cứu & Thực nghiệm Mô hình

| Phiên bản | Dataset & Codebook | Mô hình tiêu biểu | Ghi nhận chính |
| --- | --- | --- | --- |
| `v1`–`v2` | [v1](../data/v1/README.md) · [v2](../data/v2/README.md) | `phobert-v1`, `phobert-v2` | Giai đoạn thử nghiệm câu đơn & ngưỡng |
| `v3` (`v0.9`) | [v3](../data/v3/README.md) · [Codebook v3](../data/v3/CODEBOOK.md) | `phobert-v3-typeA` | Test v3 `F1 = 0,8667`; nhưng gặp `FPR_TC1 = 36,17%` trên miền `ood` của `PQ-v2` |
| **`v4` (`v1.0`)** | [Báo cáo đối đầu 5 mô hình](tests/evaluation/v4-model-comparison/REPORT.md) | **`jobshield-xlmr-v4`** | **`F1 = 0,9495`**, `Recall = 92,16%`, `FPR_TC1 = 2,13%`, `FPR_TC2 = 0,00%`, bỏ `VnCoreNLP`/Java |

### Đối đầu 5 mô hình trên `PQ-v2` (`143` mẫu `raw_text`, thuần CPU)

| Mô hình | `FPR_TC1` (`ood`, /47) | `FPR_TC2` (Sạch, /45) | `Precision` | `Recall` (/51) | `F1` | `Seg SpanF1` | `Exact` (/143) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `phobert-v3-typeA` (`v0.9`) | `36,17%` (`17/47`) | `0,00%` | `74,24%` | `96,08%` | `0,8376` | `0,2710` | `80/143` |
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

### 2. Yêu cầu phi chức năng (NFR) trên Docker CPU (`v4-xlmr`)

| Chỉ số NFR | Mục tiêu | Kết quả đo thật (`30/11/2026`) | Trạng thái |
| --- | --- | --- | --- |
| Độ trễ CPU (`64` mẫu) | `p50 ≤ 800 ms`, `p95 ≤ 2.000 ms` | **`p50 = 49,05 ms`**, **`p95 = 157,47 ms`** | **Đạt** |
| Tỉ lệ lỗi kỹ thuật (`5xx`) | `0%` | **`0 / 64` (`0%`)** (`10/10` tải đồng thời `200 OK`) | **Đạt** |
| Chi phí LLM ngoài | `≤ $0,10 / 1.000` lượt | **`$0,00`** (gỡ hoàn toàn Groq) | **Đạt** |
| RAM container AI | `≤ 2,5 GB` | **`1,787 GiB`** (đỉnh tải 10 req: **`1,813 GiB`**) | **Đạt** |
| Bảo mật 4 lớp | Chặn `100%` vi phạm | `400`, `413`, `429` (chặn spoof `X-Forwarded-For`), `5` Headers | **Đạt** |

---

## Chạy ứng dụng JobShield `v1.0`

### Cách 1 — Docker Compose cục bộ (Dev / Dự phòng Demo)

Chuẩn bị Docker Desktop và thư mục trọng số `models/v4/jobshield-xlmr-v4/`:

```powershell
docker compose up --build -d
```

Mở [http://127.0.0.1:5173](http://127.0.0.1:5173). Nginx chỉ mở cổng `5173` ra loopback máy host, gắn 5 Security Headers và chuyển tiếp `/api/*` tới `backend:5000` → `ai:8001`. Dừng cụm bằng `docker compose down`.

### Cách 2 — Triển khai Production với Caddy HTTPS

```bash
JOBSHIELD_DOMAIN=jobshield.tech docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build -d
```

Caddy tự động cấp chứng chỉ TLS Let's Encrypt, định tuyến `/api/*` & `/health` trực tiếp tới `backend:5000` (1 proxy hop giữ IP thực cho Rate Limiting), `/` tới `frontend:80`, bật `JOBSHIELD_DISABLE_DOCS=1` trên FastAPI và log rotation (`10m × 3`).

### Kiểm thử tự động

```powershell
dotnet test backend/JobShield.slnx -c Release
.\services\ai\.venv\Scripts\python.exe -m pytest services/ai/tests -q
npm --prefix frontend run build
powershell -NoProfile -File scripts/run-tests.ps1 -Live
```

GitHub Actions CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) tự động chạy 3 job kiểm thử (`dotnet test`, `pytest`, `npm run build`) trên mỗi lần `push` / `pull_request` vào `main`.

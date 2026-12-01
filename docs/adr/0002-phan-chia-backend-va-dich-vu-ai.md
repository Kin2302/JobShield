# ADR 002 — Phân chia backend chính và dịch vụ AI

## Trạng thái (Status)

Đã chấp nhận và cập nhật theo kiến trúc phát hành **`v1.0`** trên Production (`https://jobshield.tech`) ngày `01/12/2026`.

## Bối cảnh (Context)

JobShield cần tiếp nhận văn bản từ người dùng Internet qua HTTPS, bảo vệ chống quá tải/lạm dụng và che chắn hạ tầng, tách câu nhất quán, chạy suy luận `jobshield-xlmr-v4` trên CPU Python và trả về giải thích kèm kho kịch bản `G01`–`G08`.

### Các phương án cân nhắc

| Phương án | Cách tổ chức | Ưu điểm | Hạn chế |
| --- | --- | --- | --- |
| A — FastAPI xử lý toàn bộ | Python lo cả HTTP public, rate limit và AI | Gọn 1 tiến trình | Không tách biệt tầng nghiệp vụ .NET 10, khó kiểm soát vòng đời & hợp đồng dữ liệu |
| B — 2 tầng proxy (`Caddy → Nginx → Backend`) | Caddy terminate TLS rồi đẩy hết qua Nginx | Ít rule ở Caddy | Với `ForwardLimit = 1`, Backend nhận IP của Nginx (`172.18.0.1`), làm **mọi người dùng dùng chung 1 bucket Rate Limit** |
| **C — Caddy (1-hop) → Nginx/React + ASP.NET Core (.NET 10) → FastAPI (`xlmr-v4`)** | Caddy cấp HTTPS Let's Encrypt; định tuyến `/api/*` & `/health` thẳng tới `backend:5000`, `/` tới `frontend:80` | Giữ nguyên IP thực của client cho Rate Limit; cô lập mạng nội bộ; không phụ thuộc LLM bên ngoài | Cần đồng bộ `Caddyfile` và `nginx.conf` cho dev vs prod |

## Quyết định (Decision)

Chọn **Phương án C** cho bản `v1.0`:

1. **Reverse Proxy (`caddy:2-alpine`, `deploy/Caddyfile`):** Mở cổng `80/443`, tự động cấp chứng chỉ HTTPS Let's Encrypt cho `jobshield.tech`; chuyển `/api/*` (giới hạn body `32 KB`) và `/health` trực tiếp tới `backend:5000` (đúng **1 proxy hop**), các đường dẫn còn lại tới `frontend:80`.
2. **Giao diện tĩnh (`frontend` — React + Vite + Nginx):** Gắn 5 HTTP Security Headers ở `location / {}`, không mở cổng ra Internet trên Production.
3. **Backend ứng dụng (`backend` — ASP.NET Core .NET 10):**
   - `ForwardedHeadersOptions` (`Program.cs`): Chỉ tin dải mạng nội bộ loopback và Docker/LAN (`127.0.0.0/8`, `::1/128`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), chặn giả mạo `X-Forwarded-For`.
   - Rate Limiting `"analyze"` (`20 req/phút/IP`, `QueueLimit = 0` → `HTTP 429`), giới hạn body `32 KB`, `MaxTextLength = 10.000` ký tự, chặn ký tự `\0` → `HTTP 400`.
   - `SentenceSplitService` dùng `LocalSentenceSplitter` cục bộ; **gỡ hoàn toàn Groq** ở `v1.0`, loại bỏ chi phí LLM (`$0`), rò rỉ dữ liệu ra ngoài và bề mặt Indirect Prompt Injection.
   - `ScenarioCatalogLoader` nạp `RecruitmentScenarios.json` (`CatalogVersion = 2.0`) và gắn giải thích/vụ việc vào phản hồi `/api/analyze`.
4. **Dịch vụ AI (`ai` — FastAPI + `jobshield-xlmr-v4`):** Ràng buộc Pydantic (`1–500` câu, tổng `≤ 10.000` ký tự, không `\x00`), suy luận tuần tự dưới `Lock()` trên CPU, bật `JOBSHIELD_DISABLE_DOCS=1` trên production để tắt `/docs`, `/redoc`, `/openapi.json`.

## Hệ quả (Consequences)

- Không có dữ liệu người dùng hay PII gửi ra dịch vụ bên thứ ba; tỉ lệ lỗi kỹ thuật `5xx` trên tập benchmark và tải đồng thời `5/10` đạt **`0%`**.
- Bộ đếm Rate Limit hiện nằm trong RAM của `backend`; khi mở rộng ngang nhiều instance (mức `10.000` user) cần chuyển sang Redis (`ElastiCache`) như đã thiết kế trong bảng chi phí AWS.
- Hợp đồng API `GET /health` và `POST /api/analyze` được bảo vệ tự động bởi `dotnet test`, `pytest` và kiểm thử bảo mật Docker (`scripts/run-tests.ps1 -Live`).

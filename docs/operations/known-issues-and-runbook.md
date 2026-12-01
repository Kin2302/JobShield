# Nhật ký Lỗi, Hạn chế & Quy trình Vận hành (`v1.0` — `xlmr-v4` trên `main`)

Tài liệu này tổng hợp các lỗi đã xử lý trong bản phát hành chính thức đầu tiên (`xlmr-v4` trên nhánh `main`), các hạn chế đã biết của mô hình/hạ tầng cùng hướng xử lý dài hạn, và quy trình đồng bộ **Local → GitHub → Azure VM**.

---

## 1. Các lỗi đã xử lý (Nhóm A — Tầng ứng dụng & vận hành)

| Vấn đề trước đây | Nguyên nhân | Cách đã xử lý | File liên quan |
| --- | --- | --- | --- |
| Giao diện gom chung mọi lỗi `400`/`413`/`429`/`502` thành 1 câu chung và không có bộ đếm ký tự | `App.jsx` chỉ kiểm tra `!response.ok` và ném 1 thông báo mặc định | Tách thông báo tiếng Việt rõ ràng theo mã HTTP (`400`, `413` > `32 KB`, `429` quá `20 lượt/phút`, `502`/`503`/`504`), thêm bộ đếm `.../10.000 ký tự` và khóa nút gửi khi vượt ngưỡng | [App.jsx](../../frontend/src/App.jsx), [styles.css](../../frontend/src/styles.css) |
| Backend nuốt lỗi AI không ghi log khi trả `502` | `AiServiceClient` bắt `HttpRequestException`, `JsonException`, timeout và HTTP lỗi rồi trả `null` im lặng | Thêm `AnalyzeDetailedAsync` trả `FailureReason` + `UpstreamStatusCode`; `AnalyzeEndpoint` ghi log cảnh báo qua `ILoggerFactory` (tuyệt đối **không** log nội dung văn bản/PII người dùng) | [AiServiceClient.cs](../../backend/JobShield.Infrastructure/AiServiceClient.cs), [AnalyzeEndpoint.cs](../../backend/JobShield.Api/AnalyzeEndpoint.cs) |
| Docker build không truyền được link Google Forms | `frontend/Dockerfile` và `docker-compose.yml` chưa khai báo `ARG`/`ENV` cho các biến `VITE_*` | Thêm 4 `ARG`/`ENV` build-args cho Google Forms (`Góp ý kết quả` + `Đóng góp tình huống thực tế`), kiểm tra whitelist domain `https://docs.google.com/forms/d/e/.../viewform` | [Dockerfile](../../frontend/Dockerfile), [docker-compose.yml](../../docker-compose.yml), [.env.example](../../.env.example) |
| Azure VM trỏ nhánh cũ `v4-xlmr` & `test_security_live.py` hardcode `127.0.0.1` | Quy trình deploy cũ clone nhánh `v4-xlmr`; `test_internal_ports_not_exposed` luôn gọi `127.0.0.1` | Tạo `scripts/deploy-azure.ps1` tự chuyển/pull `main`, tách `tests/test_live_smoke.py` an toàn cho production (không đốt `429`), và giới hạn kiểm tra cổng nội bộ khi chạy loopback | [deploy-azure.ps1](../../scripts/deploy-azure.ps1), [test_live_smoke.py](../../tests/test_live_smoke.py), [test_security_live.py](../../tests/security/test_security_live.py) |

---

## 2. Hạn chế đã biết & Hướng xử lý dài hạn (Nhóm B — Mô hình AI & Hạ tầng)

| Hạn chế hiện tại | Tác động thực tế | Biện pháp giảm thiểu hiện tại | Hướng xử lý dài hạn (W09+) |
| --- | --- | --- | --- |
| Mô hình `xlmr-v4` còn `1/47` báo nhầm ngoài miền (`2,13%`) và `4/51` bỏ sót (`Recall 92,16%`) trên `PQ-v2` | Một số tin lừa đảo biến thể mới hoặc tin ngoài miền sát ngữ cảnh có thể lệch nhẹ | Tích hợp 2 Google Forms (`Góp ý kết quả` & `Đóng góp tình huống`) để thu thập ca khó ẩn danh | Tổng hợp dữ liệu từ Google Sheets → gán nhãn chuẩn hóa → tái huấn luyện `Dataset v5` |
| Suy luận tuần tự qua `infer_lock` trên CPU `Standard_B2s` (`2 vCPU / 4 GB RAM`) | Khi nhiều người gửi tin dài (`~10.000` ký tự) cùng lúc, độ trễ tăng theo hàng đợi (`2,4 s`/tin worst-case) | Đã gắn `4 GB swap`, giới hạn `20 req/phút/IP`, `mem_limit: 3g` cho container `ai` | Lượng tử hóa **ONNX / INT8** giảm RAM và tăng tốc CPU `2–3×` |
| Bộ đếm Rate Limit lưu trong RAM của `backend` | Reset khi restart container và không chia sẻ giữa nhiều instance nếu mở rộng ngang | Chấp nhận được ở quy mô hiện tại (`100–1.000` người dùng, `1` VM) | Chuyển sang **Redis** (`ElastiCache` / container Redis) khi scale nhiều instance (`10.000+` user) |

---

## 3. Quy trình chuẩn: Local → GitHub → Azure VM

1. **Kiểm thử toàn diện ở Local (7 bước):**
   - Sửa code xong chạy offline 5 bước: `powershell -NoProfile -File scripts/run-tests.ps1`
   - Bật Docker local (`docker compose up --build -d`) và chạy đủ 7 bước: `powershell -NoProfile -File scripts/run-tests.ps1 -Live`
2. **Đẩy lên GitHub (`main` duy nhất):**
   - `git push origin main` → GitHub Actions ([ci.yml](../../.github/workflows/ci.yml)) tự chạy 4 job: `Backend (.NET 10)`, `AI Service (FastAPI)`, `Frontend (React + Vite)` và `Frontend UI (Playwright Mock)`.
3. **Đồng bộ sang Azure VM (`https://jobshield.tech`):**
   - Tạo `.env.deploy.local` từ [.env.deploy.example](../../.env.deploy.example) (điền đường dẫn `.pem` cục bộ) và đảm bảo trên Azure VM đã có file `~/JobShield/.env` (chứa `JOBSHIELD_DOMAIN` + 4 biến Google Forms).
   - Chạy `powershell -NoProfile -File scripts/deploy-azure.ps1` để tự kiểm tra `HEAD == origin/main`, SSH vào VM pull `main`, rebuild cụm production và chạy `tests/test_live_smoke.py` xác nhận bản live xanh.

# Đo 5 NFR & Kiểm chứng qua Docker (W07)

Script [measure_nfr.py](measure_nfr.py) đo hiệu năng, tỉ lệ lỗi và kiểm chứng bảo mật trực tiếp qua cụm Docker đang chạy tại `http://127.0.0.1:5173`.

## Cách chạy

Mở PowerShell tại gốc repo `D:\DACN\JobShield` và bật môi trường ảo của dịch vụ AI:

```powershell
.\services\ai\.venv\Scripts\activate
```

### 1. Chạy thử nhanh (3 mẫu đầu, không vướng rate limit 20 req/phút)

```powershell
python tests\evaluation\w07-nfr\measure_nfr.py --mode nfr --limit 3
```

Mặc định kết quả ghi ra `tmp/w07-nfr/nfr_benchmark_raw.json` (không ảnh hưởng minh chứng chính thức).

### 2. Chạy đủ 64 mẫu & cập nhật minh chứng

Vì backend mặc định giới hạn `20 req/phút` theo IP, cần tạm nâng `RATE_LIMIT_PERMIT=200` trong `.env` (rồi `docker compose up -d`), chạy xong trả lại `20`:

```powershell
python tests\evaluation\w07-nfr\measure_nfr.py --mode nfr --out D:\DACN\documents\W07\MinhChung
```

## Ý nghĩa các chỉ số chính

| Chỉ số | Ý nghĩa |
| --- | --- |
| `latency_ms.p50` / `p95` | Độ trễ trung vị (50% request nhanh hơn mức này) và phân vị 95% trên CPU |
| `errors_5xx` | Số lỗi máy chủ `HTTP 5xx` trên tập đầu vào hợp lệ (mục tiêu `0`) |
| `label_accuracy` | Tỉ lệ dự đoán đúng nhãn tổng thể trên tập `jobshield-test-v3-64.jsonl` |
| `estimated_groq_cost_per_1000_usd` | Chi phí ước tính cho 1.000 truy vấn nếu bật Groq (`$0.0` khi tách câu cục bộ) |

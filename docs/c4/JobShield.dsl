workspace "JobShield" "Kiến trúc phát hành v1.0 (XLM-R v4 + Caddy HTTPS)" {
    model {
        student = person "Sinh viên" "Dán tin tuyển dụng hoặc hội thoại vào web để kiểm tra dấu hiệu lừa đảo và xem câu bằng chứng."
        operator = person "Người vận hành" "Nhận cảnh báo sự cố và theo dõi trạng thái dịch vụ."
        uptimerobot = softwareSystem "UptimeRobot" "Giám sát GET /health mỗi 5 phút và gửi cảnh báo qua Email (Gmail)." "External"
        gforms = softwareSystem "Google Forms / Sheets" "Thu thập góp ý kết quả (pre-fill nhãn & mã G01–G08) và đóng góp tình huống thực tế (che PII)." "External"

        jobshield = softwareSystem "JobShield (https://jobshield.tech)" "Hệ thống nhận diện dấu hiệu lừa đảo tuyển dụng tiếng Việt G01–G08 có giải thích." {
            caddy = container "Caddy Reverse Proxy" "Cấp chứng chỉ TLS Let's Encrypt; định tuyến /api/* và /health tới Backend (1 proxy hop), / tới Frontend." "Caddy 2 (Alpine)"
            web = container "Giao diện web" "Ứng dụng SPA Thám tử Shield; gắn Security Headers cho tệp tĩnh." "React / Vite + Nginx"
            api = container "Backend ứng dụng" "Kiểm soát bảo mật 4 lớp, tách câu cục bộ, gọi dịch vụ AI và gắn kho kịch bản G01–G08." "ASP.NET Core (.NET 10)" {
                limiter = component "ForwardedHeaders & RateLimiter" "Chỉ tin mạng nội bộ; giới hạn 20 req/phút/IP và body <= 32 KB." "Program.cs"
                endpoint = component "AnalyzeEndpoint" "Kiểm tra độ dài <= 10.000 ký tự, chặn null byte và tổng hợp phản hồi." "Minimal API"
                splitter = component "SentenceSplitService" "Tách câu cục bộ (LocalSentenceSplitter) và giữ nguyên tọa độ văn bản." "C# Application"
                aiclient = component "AiServiceClient" "Gọi HTTP nội bộ POST /analyze tới dịch vụ AI." "HttpClient"
                catalog = component "Kho kịch bản v2.0" "ScenarioCatalogLoader nạp RecruitmentScenarios.json nhúng khi khởi động." "JSON Embedded" "Catalog"
            }
            ai = container "Dịch vụ mô hình AI" "Suy luận thuần CPU với jobshield-xlmr-v4 (2 cổng: miền & G01–G08 theo câu); tắt Swagger trên production." "Python / FastAPI"
        }

        student -> jobshield "Kiểm tra tin tuyển dụng và xem giải thích" "HTTPS"
        student -> gforms "Gửi góp ý kết quả & đóng góp tình huống (che PII)" "HTTPS"
        uptimerobot -> jobshield "Kiểm tra sức khỏe định kỳ (GET /health)" "HTTPS"
        uptimerobot -> operator "Gửi cảnh báo khi gián đoạn" "Email (Gmail)"

        student -> caddy "Truy cập giao diện & gửi POST /api/analyze" "HTTPS (443)"
        uptimerobot -> caddy "GET /health" "HTTPS (443)"
        caddy -> web "Phục vụ tệp tĩnh SPA (/)" "HTTP (80)"
        web -> gforms "Mở 2 link Google Forms (pre-fill nhãn & mã)" "HTTPS"
        caddy -> api "Chuyển tiếp /api/* và /health (1 hop)" "HTTP (5000)"
        api -> ai "Gửi danh sách câu và raw_text" "HTTP (8001) · POST /analyze"

        caddy -> limiter "Chuyển tiếp kèm X-Forwarded-For thực" "HTTP/JSON"
        limiter -> endpoint "Cho phép qua khi đạt ngưỡng Rate Limit"
        endpoint -> splitter "Tách câu và kiểm tra ranh giới"
        endpoint -> aiclient "Gửi văn bản & câu đã tách"
        aiclient -> ai "POST /analyze" "HTTP/JSON"
        endpoint -> catalog "Ánh xạ mã G01–G08 sang giải thích & vụ việc"
    }

    views {
        systemContext jobshield "C1" {
            title "C1 - JobShield v1.0: Bối cảnh hệ thống"
            include student operator jobshield uptimerobot gforms
            autoLayout tb 260 180
        }

        container jobshield "C2" {
            title "C2 - JobShield v1.0: Các container triển khai"
            include student operator caddy web api ai uptimerobot gforms
            autoLayout tb 260 180
        }

        component api "C3" {
            title "C3 - JobShield v1.0: Thành phần bên trong ASP.NET Core"
            include caddy limiter endpoint splitter aiclient catalog ai
            autoLayout tb 260 150
        }

        branding {
            font "Arial"
        }

        styles {
            element "Element" {
                background #ffffff
                strokeWidth 3
                fontSize 24
            }
            element "Person" {
                shape Person
                stroke #15803d
                color #166534
            }
            element "Software System" {
                shape RoundedBox
                stroke #4f46e5
                color #3730a3
            }
            element "Container" {
                shape RoundedBox
                stroke #4f46e5
                color #3730a3
            }
            element "Component" {
                shape RoundedBox
                stroke #0369a1
                color #075985
            }
            element "Catalog" {
                shape Cylinder
            }
            element "External" {
                background #f4f4f5
                stroke #71717a
                color #3f3f46
            }
            relationship "Relationship" {
                color #52525b
                style dashed
                thickness 2
                fontSize 20
                width 260
            }
        }
    }
}

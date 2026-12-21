# Cấu hình theo môi trường

| Nơi khai báo | Ai đọc | Điểm cần lưu ý |
| --- | --- | --- |
| [.env.example](../../../.env.example) | [Settings](../../../app/config/settings.py) | Cấu hình nguồn, lịch, LLM, embedding, dữ liệu và các kênh |
| [.env.web.example](../../../.env.web.example) | [WebConfig](../../../app/api/config.py) | File mẫu bật web local, bản thân model mặc định tắt. Chọn legacy hoặc accounts |
| [.env.email.example](../../../.env.email.example) | [EmailConfig](../../../app/services/email/config.py) | Chỉ dùng cho môi trường được phép bật mail |
| [.env.container.example](../../../.env.container.example) | Compose local | Biến trong `environment` của service ưu tiên hơn `env_file`. Tạo khóa CSRF riêng |
| [.env.production.example](../../../.env.production.example) | [Policy HTTPS](../../../scripts/validate_deployment.py) | File thật thuộc operator, mode 0600. Điền host, cặp nguồn và khóa riêng trước khi xác minh |

## Thiết lập thường nhầm

- `WEB_PUBLIC_ORIGIN` gồm scheme, host và cổng của trình duyệt, không có path. `WEB_ALLOWED_HOSTS` chỉ chứa hostname. Trong accounts, API vẫn nghe loopback. Với HTTPS, dùng một origin và trusted proxy.
- `RSS_SOURCES`, `GITHUB_REPOSITORIES` và `HF_SOURCES` khai báo đầu vào ở native và [HTTPS](../../Operations/Runbook.md#operating-gates). `WEB_PUBLIC_SOURCES` chọn nội dung cho web. `MCP_ALLOWED_SOURCE_NAMES` là danh sách riêng. Không có biến nào trong hai danh sách công khai tự thu thập tin.
- `ACQUISITION_SCHEDULE_ENABLED` điều khiển đăng ký lịch. `ACQUISITION_RUN_ON_STARTUP` cho phép thêm lượt thu thập ban đầu. `KNOWLEDGE_UPDATE_ENABLED` nối xử lý vào job đến hạn.
- Đặt `LLM_FALLBACK_PROVIDERS=[]` để tắt dự phòng. `EMBEDDING_PROVIDER` chọn đường vector riêng. Địa chỉ localhost luôn tính từ tiến trình gọi.
- Giữ `COHERE_API_KEY` và `QDRANT_API_KEY` trong ví dụ native dù có thể để rỗng khi không dùng. Không thêm tùy ý biến native vào profile HTTPS có allowlist.

Settings được cache trong tiến trình. Sau khi đổi cấu hình, khởi động lại native hoặc tạo lại container phù hợp. Không in toàn bộ env hay kết quả Compose đã nội suy ra log. [Hướng dẫn chạy](../../../README.md#getting-started).

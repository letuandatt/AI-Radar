# Topology triển khai

## Trên host Linux cách ly

```mermaid
flowchart TD
  Client["Trình duyệt qua điểm vào tin cậy"] --> Edge["HTTPS trên 127.0.0.1 cổng 443"]
  Edge --> Proxy["Nginx cổng 8443"]
  Proxy --> SPA["Web bundle"]
  Proxy --> App["FastAPI trên loopback cổng 8000"]
  App --> Disk[(app_data)]
  App --> Q["Qdrant TLS cổng 6333"]
  Q --> Vec[(qdrant_data)]
  App --> Model["Endpoint mô hình đã cấu hình"]
```

[Compose gốc](../../../docker-compose.yml) đặt proxy và app chung network namespace. Cổng publish khai báo ở app nhưng proxy xử lý kết nối ngoài. [Override HTTPS](../../../docker-compose.prod.yml) thay port, image, thiết lập TLS và env. Nginx phục vụ deep link về SPA, chuyển API tới loopback. Không công khai cổng API hoặc storage.

| Profile | Khác biệt chính |
| --- | --- |
| Native | Vite chuyển tiếp `/api/`, chỉ Qdrant dùng override dev và thư mục trên host |
| Docker local | Proxy HTTP 8080, Qdrant qua mạng riêng, hai volume có tên |
| Staging và production | Host riêng, SHA và digest được duyệt, khóa riêng, Qdrant có TLS và xác thực, backup mã hóa ngoài máy |

Không ghép override dev với production. Không đổi tên Compose project trong lúc nâng cấp vì có thể chọn bộ volume trống. [Chuyển dữ liệu](../../Deployment.md#transfer-or-upgrade-without-overwriting-the-source) · [Vận hành](../../Operations/Runbook.md).

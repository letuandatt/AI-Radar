# Phối hợp giữa các thành phần

## Khởi động web

```mermaid
sequenceDiagram
  participant Main as app.main
  participant Registry as Registry
  participant Repo as Repository
  participant API as FastAPI
  Main->>Registry: Khởi tạo theo thứ tự
  Registry->>Repo: Mở kho và chỉ mục
  Repo-->>Registry: Dịch vụ đã gắn
  alt WEB_ENABLED
    Registry->>API: Gắn dịch vụ và thiết lập phiên
    API->>API: Bắt đầu lấy mẫu sức khỏe
  end
  Main->>Registry: Kiểm tra lịch đến hạn
```

[Startup](../../../app/core/application.py) dựng cả các thành phần xử lý nền. Web có thể tắt bằng cấu hình. Worker mail, handler OA và giám sát có vòng đời theo [lifespan](../../../app/api/factory.py). Cần phân biệt API chưa chạy với API đang chạy nhưng chưa có mẫu readiness.

## Hai lần kiểm tra cho một thao tác ghi

[SecurityBoundary](../../../app/api/security.py) kiểm tra request. [AccountBoundary](../../../app/api/account_boundary.py) xác định người gọi và bằng chứng phiên. Với thao tác dùng `write_guard`, backend đọc lại phiên và quyền trong transaction ghi. Ví dụ, một Admin có thể bị thu hồi quyền trong lúc Manual Add chờ mạng.

## Khi dừng

Dừng nguồn yêu cầu mới và tác vụ ghi trước khi sao lưu. Chờ service và worker kết thúc. Kiểm tra job hoặc giao nhận chưa có kết quả cuối thay vì tự phát lại sau restart. [Runbook](../../Operations/Runbook.md#abort-and-recovery).

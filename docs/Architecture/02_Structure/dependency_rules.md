# Quy tắc phụ thuộc

## Backend

[Registry](../../../app/core/registry.py) điều phối vòng đời thành phần. Bootstrap được phép biết adapter cụ thể để tạo dịch vụ. Các route nhận dịch vụ đã gắn qua trạng thái ứng dụng. Giữ việc tạo client bên ngoài hàm xuất schema để CI không cần mở DB hay gọi mô hình.

API sử dụng dịch vụ nghiệp vụ. Một số dịch vụ cần trực tiếp giao dịch SQLite, ví dụ [quota](../../../app/services/identity/quota.py) hoặc [feedback cá nhân](../../../app/services/feedback/personal.py). Không tách phép kiểm tra phiên và thao tác ghi của chúng thành hai transaction độc lập.

## Client

[Orval](../../../web/orval.config.ts) lấy kiểu và route từ [schema](../../../web/openapi.json). Sửa model backend trước rồi sinh lại client. Phần [HTTP](../../../web/src/api/http.ts), [phiên](../../../web/src/api/session.ts) và [đọc SSE](../../../web/src/api/chatStream.ts) có hành vi riêng cần kiểm thử.

## Tích hợp

Một yêu cầu MCP không có phiên web. Một callback không lấy vai trò Admin. Mỗi điểm vào tự xác minh thông tin tương ứng. Không dùng credential của kênh này để cấp quyền cho kênh khác. [Chi tiết](../../SDD/09_External_Integrations.md).

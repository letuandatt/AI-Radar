# Ràng buộc kiến trúc

| Ràng buộc | Lý do | Khi thay đổi |
| --- | --- | --- |
| Một app và một chủ lịch trên kho | Trạng thái lịch theo file, gồm cả lần thử và thành công | Cần cơ chế phối hợp trước khi thêm replica |
| API accounts nghe trên loopback | Proxy duy trì Host, origin và phiên | Đổi hostname phải rà lại cookie, callback và deep link |
| Qdrant riêng từng môi trường | Mô hình và kích thước vector gắn với dữ liệu | Thử collection riêng, đối chiếu ID và mẫu tìm |
| SQLite và WAL đi cùng nhau | Dữ liệu mới có thể chưa checkpoint | Dùng backup nhất quán thay vì sao chép file đang mở |
| Một cặp image đã duyệt | Proxy chứa giao diện, app chứa API | Rollback đồng bộ cả hai, kiểm tra schema và volume |
| Một phiên bản ổn định trong cửa sổ đo | Thay đổi code hoặc tải có thể làm lệch kết quả | Ghi lại cấu hình, bắt đầu lại phép đo bị ảnh hưởng |

[Giới hạn sản phẩm](../../SDD/14_Limitations.md) · [Giám sát](../../Operations/Monitoring.md)

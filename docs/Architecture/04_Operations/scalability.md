# Giới hạn tải và đo sức chứa

Đơn vị mở rộng hiện tại là một host với một chủ lịch, volume riêng và một tiến trình app. Việc thêm replica cần giải quyết quyền sở hữu job, concurrency SQLite, cập nhật chỉ mục, hàng đợi RAM và phạm vi metrics trước.

## Đo theo tải

| Pha | Chỉ số nên ghi |
| --- | --- |
| Nghỉ và khởi động | Thời gian đến ready, RAM từng container, CPU, dung lượng image |
| Thu thập và xử lý | Số nguồn, số bài vào và qua lọc, số bài ghi, lỗi, thời lượng và token |
| Tìm kiếm và chat | Tỷ lệ thành công theo phương thức, mẫu độ trễ, quota, timeout và số lượt mô hình |
| Sao lưu và khôi phục | Kích thước DB, snapshot, tar, bản mã hóa, lưu lượng ngoài máy và thời gian kiểm tra lại |

## Diễn giải

Khi inference chạy trên host khác, RAM app không gồm model. Giữ thông tin kiến trúc native hoặc giả lập cùng kết quả. Tách lần dựng lại chỉ mục khỏi mức tăng dữ liệu thường ngày. Đo khi không có truy cập web để xác nhận lịch vẫn chạy.

Chỉ ước lượng chi phí sau khi có tải đại diện và giá của dịch vụ đã chọn. [Cách lấy mẫu](../../Operations/Monitoring.md#candidate-evidence) · [Giới hạn hiện tại](../../SDD/14_Limitations.md).

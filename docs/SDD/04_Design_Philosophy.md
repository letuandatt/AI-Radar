# 04 · Nguyên tắc thiết kế

## Tái sử dụng dữ liệu đã kiểm tra

Trang bài đọc từ kho đã lưu. Mở digest không chạy thu thập hay gửi tin. Cùng một ID liên kết bản ghi, chỉ mục và trích dẫn. Khi bài thay đổi hoặc bị ẩn, phải xét lại phạm vi truy cập trước khi dùng.

## Giới hạn vai trò của mô hình

LLM hỗ trợ trích xuất, phân tích và diễn đạt. Backend xác định tập bài được đọc, quota, quan hệ giữa ID và bằng chứng, quyền Admin và điều kiện gửi. Nếu mô hình trả mã ngoài tập bằng chứng, backend không tự đoán một ID gần đúng.

## Giữ thao tác có tác dụng phụ rõ ràng

- Đọc feed tách khỏi cập nhật kho. Lịch và CLI có quyền ghi cần chủ sở hữu cụ thể.
- Xem bản tin, duyệt công khai và giao nhận là ba bước có thể thành công hoặc thất bại độc lập.
- Kiểm tra ứng viên công khai chỉ đọc. Tạo phiên thử và chat yêu cầu tùy chọn riêng, trên staging.
- Phục hồi bắt đầu bằng kiểm tra và chỉ ghi sang đích mới khi xác nhận cách ly.

## Bảo trì

Ưu tiên giữ một backend theo module. Tách tiến trình khi vòng đời, mức quyền hoặc yêu cầu cách ly khác nhau. [Decision Log](../DecisionLog/README.md) giải thích đánh đổi và những giả định thiết kế đã thay đổi.

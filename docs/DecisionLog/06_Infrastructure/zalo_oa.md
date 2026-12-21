# Zalo OA là kênh tùy chọn

**Thay thế · 1.0.0**

## Bối cảnh

Thiết kế ban đầu dùng OA làm giao diện duy nhất. Trình đọc web đã có quyền tài khoản, trích dẫn và lịch sử bản tin.

## Quyết định hiện hành

Web phục vụ người đọc. OA chỉ nhận webhook hợp lệ của chủ đã cấu hình. Gửi chủ động cần bằng chứng chính sách riêng. Thư qua Brevo có cơ chế consent và suppression độc lập.

## Đánh đổi

Giữ OA tắt khi chưa xác minh. Chữ ký đúng của một sự kiện không tự cho phép gửi bản tin. Phải tách kết quả webhook, QA và giao nhận.

[Đối chiếu triển khai](../../API.md#webhooks) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

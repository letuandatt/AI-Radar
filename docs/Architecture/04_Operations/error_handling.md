# Xử lý lỗi theo phạm vi

| Dấu hiệu | Kiểm tra đầu tiên | Phản ứng |
| --- | --- | --- |
| Web dừng ở phiên | `GET /api/v1/auth/session` từ đúng origin | Kiểm tra API, proxy, mode và cookie. Không chuyển tự động thành legacy |
| Health 200, ready 503 | Tuổi mẫu, SQLite, owner, Qdrant và thư mục ghi | Giữ ingress đóng, kiểm tra host nếu không thể xác minh phiên |
| Ready 200 nhưng degraded | Chi tiết Admin, BM25, lịch và dịch vụ tùy chọn | Xử lý thành phần lỗi và thử truy vấn mẫu trước khi duyệt |
| Chat trả lỗi | Phân biệt 401/403, 404, 429, 503 và SSE error | Làm mới phiên, bỏ ghim sai, chờ quota hoặc kiểm tra provider |
| Lưu bài một phần | Đối chiếu kết quả indexing, analysis và importance | Không thêm lại URL một cách mù quáng. Kiểm tra ID và chỉ mục |
| Gửi chưa rõ kết quả | Trạng thái trong sổ giao nhận và phía nhà cung cấp | Dừng gửi lại đến khi đối soát xong |
| Khôi phục dở dang | Workspace và collection đích | Cách ly, giữ bằng chứng và chuẩn bị đích mới |

## Chính sách thử lại

Lỗi tạm thời ở adapter có thể được thử lại theo giới hạn riêng. Lịch ghi mốc trước khi chạy. Client không tự lặp lệnh thay đổi tài khoản, gửi thông báo hoặc tính quota. Phép kiểm tra sau triển khai có thể thử lại GET health và ready theo tùy chọn.

[Ma trận sự cố](../../Operations/IncidentMatrix.md) · [Xử lý lỗi HTTP](../../API.md#xử-lý-lỗi)

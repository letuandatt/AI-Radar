# 15 · Các hướng đánh giá tiếp theo

Đây là các câu hỏi để quyết định sau khi có số đo. Không gán mốc release cho các đề xuất này.

| Câu hỏi | Dữ liệu cần có để quyết định |
| --- | --- |
| Một VM có đủ cho thời gian đầu? | RAM nền và đỉnh, CPU, thời gian chờ xử lý, tốc độ tăng đĩa kể cả snapshot, băng thông và giá theo ngày kiểm tra |
| Có nên tách frontend và backend? | Khả năng giữ một origin qua proxy, deep link, session, SSE và độ trễ từ người đọc |
| Có nên bật gửi mail và đăng ký? | Chính sách triển khai đã chỉnh và được duyệt, inbox thử, tracking tắt, callback, chống gửi trùng, xử lý khi mất worker |
| Có cần thay chiến lược truy xuất? | Bộ truy vấn đại diện, tỷ lệ tìm đúng bằng chứng, chi phí, độ trễ p95 và lỗi vượt phạm vi |
| Có cần thêm tiến trình xử lý? | Tình trạng khóa SQLite, thời gian backlog, khả năng phân quyền chủ lịch và phối hợp khôi phục |

Ưu tiên hoàn tất [nghiệm thu hiện tại](../Operations/ReleaseChecklist.md) trước khi thay đổi topology. Duy trì bản demo tĩnh độc lập. Mọi thay đổi nhà cung cấp cần quyết định riêng về dữ liệu và chi phí.

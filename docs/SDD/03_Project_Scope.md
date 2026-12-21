# 03 · Phạm vi

## Theo cách chạy

| Khả năng | Mock | Native | Docker local | HTTPS được kiểm tra |
| --- | --- | --- | --- | --- |
| Dữ liệu | Fixture trình duyệt | SQLite của host | Volume theo project | Volume riêng từng môi trường |
| Web | Vite 5173 | Vite 5173 và API 8000 | Proxy 8080 | Proxy 443 trên loopback |
| Danh tính | Mô phỏng khi vào trang xác thực | Legacy mặc định hoặc accounts | Accounts | Accounts qua trusted proxy |
| Thu thập theo lịch | Không | Mặc định bật | Theo settings, mặc định bật | Ví dụ tắt, validator cho phép bật lịch |
| Đăng ký và gửi | Giả lập | Có điều kiện, mặc định đóng đăng ký | Tắt bằng Compose | Validator bắt buộc tắt |
| MCP | Không | Tiến trình độc lập, opt-in | Tắt | Tắt |

Cấu hình HTTPS có danh sách biến được phép. [Validator](../../scripts/validate_deployment.py) kiểm tra riêng danh sách RSS, GitHub, Hugging Face và các tùy chọn discovery. Muốn bật lịch phải cấu hình ít nhất một nguồn hoặc bật discovery. Phải xác minh tập nguồn thực sự được nạp và kết quả từng lượt chạy.

## Nghiệp vụ đã có

- Thu thập RSS, GitHub, Hugging Face. Có khám phá GitHub và Hugging Face tùy chọn. Admin có thể thêm URL công khai khi cấu hình Groq.
- Làm sạch, chuẩn hóa, lọc, trích xuất, lưu và tra cứu. Phân tích nội dung, nhóm đa nguồn, mẫu, xu hướng, tầm quan trọng và tổng hợp có các dịch vụ riêng.
- Web đọc tin, tìm kiếm, chat kèm trích dẫn, feedback, bản tin đã lưu, hồ sơ và quản trị.
- Xuất dữ liệu có giới hạn qua MCP. Có adapter Brevo, webhook Zalo OA và kênh log. [Điều kiện từng tích hợp](09_External_Integrations.md).

## Giới hạn

Mỗi môi trường dùng một máy với một chủ lịch. Chưa có triển khai nhiều replica, tự động chuyển vùng khi lỗi, kênh gửi đã được duyệt trên môi trường thật hay cam kết thời gian phục hồi. Kiểm thử staging và phát hành có tiêu chí riêng. [Các giới hạn khác](14_Limitations.md).

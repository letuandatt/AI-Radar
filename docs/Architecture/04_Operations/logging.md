# Nhật ký và số đo

| Cần trả lời | Dữ liệu cần xem | Giới hạn |
| --- | --- | --- |
| Request nào thất bại? | [Middleware](../../../app/api/middleware.py), X-Request-ID và mã sự kiện | Không dùng cookie hoặc email làm khóa tra cứu log |
| Có bao nhiêu lỗi từ lúc khởi động? | [Metrics](../../../app/core/metrics.py), snapshot cùng tiến trình | Restart đặt lại số đếm. Chuỗi vắng mặt chưa có số liệu |
| Một batch đã xử lý gì? | [RunMetrics](../../../app/core/run_metrics.py), JSONL và run_id | Không phát lại JSONL vào HTTP counters |
| Ai thay đổi quyền? | Sự kiện bảo mật trong SQLite | Chỉ quyền audit, có chính sách lưu riêng |
| Gửi đã hoàn tất chưa? | Sổ giao nhận và biên nhận phía kênh | Trạng thái accepted chưa chứng minh đến hộp thư |

## Nội dung được ghi

Dùng `LOG_FORMAT=json` khi triển khai. [Logger](../../../app/core/logger.py) lọc trường được phép. Đặt mức log tùy nhu cầu, giữ riêng log host. Không xuất header xác thực, nội dung tin, URL có token, prompt, payload model hay dump môi trường vào ticket.

Số liệu HTTP nhóm theo route template, verb và trạng thái. Xem [Monitoring](../../Operations/Monitoring.md) để đọc histogram, xác định lần reset và thu bằng chứng trong cửa sổ 24 giờ.

# Bản tin theo ngày UTC

Lịch acquisition trong ứng dụng không tự chạy lệnh gửi bản tin. Người vận hành chịu trách nhiệm chuẩn bị đầu vào, lên lịch CLI riêng và theo dõi kết quả.

## Tạo hoặc lấy bản lưu

[send_digest](../../../scripts/send_digest.py) nhận ngày UTC đã kết thúc, mặc định hôm qua. Dry-run kiểm tra ngày và kế hoạch trước khi mở kho. Khi `DIGEST_ENABLED=false` hoặc không có kênh, lệnh thật có thể kết thúc thành công mà không gửi gì.

```bash
python -m scripts.send_digest --dry-run
```

Khi được bật, [publish](../../../app/services/notification/digest.py) đọc snapshot ngày, nếu thiếu mới gọi [generator](../../../app/services/digest/generator.py). Bước này dùng SQLite, không khởi động LLM hay tự thu thập bài.

| Tình huống | Kết quả |
| --- | --- |
| Thiếu tài liệu đã tinh chỉnh, phân tích hoặc điểm | Có thể trả `not_ready`. Kiểm tra dữ liệu upstream |
| Đã có bản lưu | Tái sử dụng bản đó. Dựng lại nội dung không cấp phép gửi lại |
| Không có mục được chọn | `empty`, không gửi |
| Có mục phù hợp | Nhóm theo cấu hình, chọn tối đa 5 mục mỗi nhóm, chuyển thông điệp tới dịch vụ gửi |

## Đọc và duyệt

Admin kiểm tra [bản tin lưu](../../../app/api/v1/routes.py). Để công khai, dùng [review-digest](../../API.md#duyệt-bản-tin) trong terminal riêng. Backend kiểm tra lại bằng chứng, nguồn và dấu vân tay tại thời điểm đọc. Các tổng hợp không truy được đầy đủ thành viên có thể bị chặn. Guest và User chỉ đọc bản đã duyệt còn hợp lệ.

## Giao nhận

Kênh log dùng cho kiểm tra khi được cấu hình. Email cần cấu hình Brevo, callback, đồng ý nhận và không bị chặn. Zalo chủ động cần quyền gửi riêng. Lệnh gửi sử dụng chính sách kênh và trạng thái pause khi dựng dịch vụ.

`accepted` chỉ xác nhận nhà cung cấp nhận yêu cầu. Nếu `unknown` hoặc `sending` tồn đọng, đối soát với biên nhận trước khi chạy lại. Trạng thái ở [Notification Center](../../API.md#admin-dashboard) dùng cùng SQLite với job. Cả hai profile Compose hiện tắt gửi.

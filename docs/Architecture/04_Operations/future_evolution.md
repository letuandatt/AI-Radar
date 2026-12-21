# Đánh giá thay đổi kiến trúc

Mục này ghi điều kiện để đánh giá phương án mới. Kiến trúc hiện tại được mô tả ở [Deployment view](deployment_view.md).

| Nếu cần | Điều kiện phải giữ | Thử nghiệm đầu tiên |
| --- | --- | --- |
| Tách web tĩnh | Cùng origin cho API, bảo toàn Host và cookie, xác thực deep link | Đăng nhập, thu hồi phiên, kiểm tra SSE và tải lại trang Admin trên staging |
| Đưa backend lên VM | Ổ đĩa bền vững, Qdrant riêng, khóa ngoài image | Đo 24 giờ và phục hồi trên máy độc lập |
| Tách xử lý batch | Một chủ job, checkpoint và quyền xuất bản rõ ràng | Dừng giữa job, khởi động lại và đối chiếu ID |
| Thay model embedding | Không trộn vector giữa hai không gian nhúng | Dựng chỉ mục riêng, so top-k, quyền và độ trễ, thử quay lui |
| Mở một kênh gửi | Consent, chính sách dữ liệu, kiểm tra callback và chống trùng | Thử hộp thư hoặc người nhận được duyệt, gồm timeout sau khi gửi |

Ghi lại nguyên nhân, chi phí, tác động dữ liệu và phương án quay lui ở [Decision Log](../../DecisionLog/README.md). Giữ demo tĩnh độc lập trong quá trình thử.

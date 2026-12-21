# 02 · Mục tiêu sản phẩm

| Mục tiêu | Cách kiểm chứng |
| --- | --- |
| Theo dõi nhiều nguồn mà không nhập lại từng bài | Chạy batch trên tập đã biết, so sánh ID và số bản ghi khi chạy lại |
| Có thể kiểm tra nguồn gốc | Mở bài từ kết quả, đối chiếu URL và ID với bằng chứng của câu trả lời |
| Tìm được cả tên kỹ thuật lẫn khái niệm | So sánh keyword, vector và hybrid trên cùng tập bài được phép |
| Chia sẻ có kiểm soát | Guest và User không đọc được mẫu nội bộ qua chi tiết, tìm kiếm, bài liên quan, digest và chat |
| Tách dữ liệu cá nhân | Hai tài khoản đánh giá cùng bài độc lập, mỗi tài khoản có quota riêng |
| Giảm rủi ro khi vận hành một mình | Xác thực cấu hình, kiểm tra HTTPS, diễn tập mất dịch vụ, phục hồi và đo lại trên máy đích |

## Cách đánh giá

Đo chất lượng trả lời với bộ câu hỏi và bằng chứng đã duyệt. Ghi riêng câu không đủ nguồn và lỗi kỹ thuật. Số bài thu thập không cho biết bao nhiêu bài hợp lệ hoặc được phép xuất bản.

Đo thời gian, RAM, CPU, tăng trưởng đĩa và token trên tải đại diện. Mục tiêu tiết kiệm chi phí cần số đo thực tế và bảng giá tại thời điểm lựa chọn. [Quy trình theo dõi](../Operations/Monitoring.md) tách dữ liệu CI mô phỏng khỏi bằng chứng chọn hạ tầng.

# 14 · Giới hạn đã biết

| Giới hạn | Hệ quả thực tế |
| --- | --- |
| Một máy và một chủ lịch | Mất máy ảnh hưởng cả API và xử lý lịch. Không nhân bản app trỏ vào cùng volume để tăng tải |
| Kho và chỉ mục tách biệt | Lưu SQLite có thể thành công trước khi đồng bộ xong. Kiểm tra cả mẫu tìm kiếm và quyền |
| Một vector theo bài | Một chi tiết nhỏ có thể khó tìm trong bài dài. Kiểm tra thêm từ khóa hoặc ghim bài |
| Câu trả lời phụ thuộc dữ liệu | Trích dẫn đúng ID không đảm bảo phát biểu đúng. Cần đối chiếu nguồn và ngày |
| Không có lịch sử hội thoại dài hạn phía server | `conversation_id` dùng đối chiếu. Khi đổi phiên, nội dung tạm có thể mất |
| Chất lượng đầu vào khác nhau | RSS có thể chỉ chứa tóm tắt. Mốc thu thập có thể khác ngày xuất bản |
| Có bài chưa đủ tạo digest | Cần intelligence đã tinh chỉnh, phân tích và điểm đã lưu. Muốn hiển thị công khai còn cần duyệt |
| Worker giữ việc trong RAM | Khởi động lại có thể mất thư chờ hoặc câu hỏi OA chưa xử lý. Đối chiếu sổ giao nhận trước khi thử lại |
| Ràng buộc same-origin | Đưa riêng giao diện tĩnh lên một tên miền khác chưa tạo được ứng dụng có phiên và CSRF |
| Tải thử tổng hợp | Số đo CI chưa xác định chi phí cloud, năng lực inference, độ sẵn sàng hay thời gian phục hồi ngoài máy |

## Điều kiện còn cần xác minh cho ứng viên

Theo dõi đủ 24 giờ, dùng bản sao mã hóa trên máy độc lập, kiểm tra đường quay lại native 0.8.0 và ghi phê duyệt. Chỉ xác minh mail hoặc đăng ký trong cấu hình riêng đã được duyệt. [Checklist phát hành](../Operations/ReleaseChecklist.md).

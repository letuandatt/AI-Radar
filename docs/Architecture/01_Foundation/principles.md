# Nguyên tắc kiến trúc

1. **Quyền do backend quyết định.** Giao diện có thể ẩn nút, nhưng route, transaction và phạm vi ID vẫn phải kiểm tra lại. [Policy](../../../app/services/identity/policy.py).
2. **Giữ bằng chứng.** Lưu thông tin nguồn và ngày cùng bản ghi. Nhãn trích dẫn chỉ có nghĩa trong từng câu trả lời. [QA](../03_Runtime/question_answering_pipeline.md).
3. **Tách thao tác đọc và tác dụng phụ.** Đọc bản tin không phát lại thông báo. Kiểm tra mặc định không gửi chat. [Digest](../03_Runtime/daily_digest_pipeline.md).
4. **Xác nhận từng lớp.** Thành công SQLite, xếp hạng, công khai và gửi là các kết quả riêng. [Luồng dữ liệu](../03_Runtime/data_flow.md).
5. **Giới hạn tài nguyên.** Một chủ lịch, giới hạn đồng thời và kích thước dữ liệu, hàng đợi hữu hạn. Hàm đồng bộ cần tách khỏi event loop ở đường HTTP. [Giới hạn](constraints.md).
6. **Cấu hình rõ ràng.** Đồng ý dùng Groq cho một tác vụ không tự cấp quyền gửi nội dung tới mọi tích hợp. Kiểm tra từng đường ra ngoài. [Cấu hình](../04_Operations/configuration.md).

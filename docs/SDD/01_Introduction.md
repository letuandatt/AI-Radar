# 01 · Giới thiệu

AI-Radar phục vụ người muốn theo dõi tin AI từ nhiều nguồn mà vẫn có thể kiểm tra lại bằng chứng. Một bài đã lưu có thể xuất hiện trên trang tin, trong kết quả tìm kiếm, trong ngữ cảnh trả lời hoặc làm bằng chứng cho bản tin ngày. Mỗi bề mặt có chính sách hiển thị riêng.

## Một hành trình đọc

1. Khách mở trang chủ. Trình duyệt kiểm tra phiên và tải các bài đã cho phép. Khi chưa có nguồn công khai, trang có thể trống.
2. Khách lọc theo nguồn hoặc tìm từ khóa. Mở chi tiết để xem văn bản, tóm tắt, metadata và đường dẫn gốc.
3. Người có tài khoản đăng nhập để dùng tìm kiếm ngữ nghĩa, gửi đánh giá hoặc hỏi về bài. Câu trả lời cho phép quay về từng nguồn trích dẫn.
4. Admin xem trạng thái hệ thống, nguồn riêng, chi phí mô hình và kết quả gửi. Chủ máy chịu trách nhiệm sao lưu, khóa ký và chuyển phiên bản.

## Ranh giới phiên bản

Thiết kế này mô tả bản ứng viên 1.0.0, API v1. Bản native hỗ trợ legacy và accounts. Hai cấu hình Compose sử dụng accounts. Mock là bản xem giao diện với dữ liệu giả. Các tính năng có code nhưng đang đóng trong cấu hình triển khai được ghi riêng ở [phạm vi](03_Project_Scope.md).

[Đọc tiếp mục tiêu](02_Objectives.md) · [Mục lục](README.md)

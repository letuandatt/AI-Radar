# Chọn Ollama hoặc Groq theo tác vụ

**Thay thế · 1.0.0**

## Bối cảnh

Đề xuất đầu dùng Groq làm mặc định cho toàn bộ ứng dụng. Cần hỗ trợ xử lý trên máy riêng và kiểm soát khi nào dữ liệu rời máy.

## Quyết định hiện hành

Ollama mặc định, Groq tùy chọn. Cho phép tối đa một fallback khác primary. Manual Add chỉ dùng Groq khi có key và model. Thiếu cấu hình thì route này không sẵn sàng.

## Đánh đổi

Ollama cần tài nguyên máy và model cục bộ. Groq cần khóa, mạng và ngân sách. Phải đánh giá lại đường truyền dữ liệu cả khi chỉ thêm provider dự phòng.

[Đối chiếu triển khai](../../../app/services/repository/bootstrap.py) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

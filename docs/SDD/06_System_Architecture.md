# 06 · Kiến trúc hệ thống

Backend Python là một modular monolith. Module nghiệp vụ được dùng lại trong web và các lệnh một lần. SQLite, Qdrant, chỉ mục BM25 và trạng thái lịch cần tồn tại qua lần khởi động lại.

```mermaid
flowchart TD
  UI["React và Vite"] --> Edge["Proxy cùng origin"]
  Edge --> API["FastAPI"]
  API --> Services["Dịch vụ nghiệp vụ"]
  Jobs["Lịch và CLI"] --> Services
  Services --> DB[(SQLite)]
  Services --> Search["BM25 và Qdrant"]
  Services --> Models["LLM và embedding"]
  Services --> Channel["Kênh được phép"]
  MCP["MCP chỉ đọc"] --> DB
  MCP --> Search
```

## Quyết định khi khởi động

[Application](../../app/core/application.py) đăng ký các thành phần theo thứ tự phụ thuộc. Kho và retrieval được dựng trước web. [Bootstrap API](../../app/api/bootstrap.py) chỉ gắn những dịch vụ khả dụng. Ví dụ, thiếu cấu hình Groq có thể làm Manual Add không sẵn sàng trong khi đọc tin vẫn hoạt động.

[Factory](../../app/api/factory.py) cũng tạo được ứng dụng phục vụ xuất schema ngoại tuyến. Có route trong schema chưa đủ để kết luận dịch vụ đã bật. Khi chạy thật, cấu hình, tài khoản và tình trạng phụ thuộc quyết định kết quả.

## Ba đường dữ liệu

1. **Cập nhật** ghi bài, metadata và chỉ mục. CLI cập nhật có bước phân tích riêng. Manual Add nhận một URL. [Chi tiết](../Architecture/03_Runtime/knowledge_update_pipeline.md).
2. **Tương tác** xác minh phiên, xác định phạm vi, đọc kho hoặc truy xuất bằng chứng và trả lời. [Chi tiết](../Architecture/03_Runtime/question_answering_pipeline.md).
3. **Xuất bản** dùng các kết quả tổng hợp đã lưu, tạo snapshot, kiểm tra quyền công bố và gửi qua kênh đã bật. [Chi tiết](../Architecture/03_Runtime/daily_digest_pipeline.md).

## Ranh giới triển khai

Compose tách proxy và app thành hai image chung network namespace. Qdrant thuộc mạng lưu trữ riêng. Ollama phải có địa chỉ truy cập được nếu sử dụng. CLI và MCP có vòng đời riêng. Xem [topology](../Architecture/04_Operations/deployment_view.md) và [quy tắc phụ thuộc](../Architecture/02_Structure/dependency_rules.md).

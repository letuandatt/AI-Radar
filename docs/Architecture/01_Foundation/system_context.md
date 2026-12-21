# Bối cảnh và tác nhân

```mermaid
flowchart TD
  Reader["Khách và người đọc"] --> Web["Web AI-Radar"]
  Admin["Admin"] --> Web
  Web --> Api["API và nghiệp vụ"]
  Op["Người vận hành host"] --> Cli["CLI riêng"]
  Cli --> Data[(Kho dữ liệu)]
  Api --> Data
  Api --> Models["Mô hình đã chọn"]
  Tools["MCP client"] --> Mcp["MCP chỉ đọc"]
  Mcp --> Data
```

| Tác nhân | Có thể làm gì | Ranh giới |
| --- | --- | --- |
| Khách | Đọc nguồn công khai, lọc và tìm từ khóa | Không có quyền chat hoặc xem giám sát |
| User | Hỏi đáp, tìm ngữ nghĩa và lưu đánh giá | Cùng tập nguồn công khai với Guest |
| Admin | Quản trị tài khoản, đọc nội bộ và vận hành kênh trong phạm vi cấu hình | Không mặc nhiên có quyền shell, backup hay khóa ký |
| Người vận hành | Khởi tạo, cấp cấu hình, chuyển dữ liệu và xử lý sự cố | Cần kiểm soát riêng quyền vào host |
| MCP client | Đọc và tìm trên danh sách tên nguồn được duyệt | Không kế thừa phiên web |

Callback của Brevo và OA đi qua điểm nhận riêng nếu được bật. Lịch thu thập có thể hoạt động ngay cả khi không có người đọc. [Tích hợp](../../SDD/09_External_Integrations.md) · [Quyền web](../../API.md#danh-mục-http).

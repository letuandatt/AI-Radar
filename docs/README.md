# AI-Radar · Tài liệu 1.0.0

AI-Radar thu thập tin AI, tổ chức thành kho bài viết, tìm kiếm và trả lời kèm nguồn. Giao diện mở ở trang tin. Người đọc đăng nhập khi cần dịch vụ cá nhân. **1.0.0 là bản ứng viên**. Nghiệm thu vận hành, phát hành và mở dịch vụ là các bước riêng.

## Bắt đầu từ việc bạn cần làm

| Mục tiêu | Tài liệu | Dấu hiệu thành công |
| --- | --- | --- |
| Xem giao diện | [README](../README.md#getting-started) | Vite mock hiển thị bài mẫu mà không cần Python |
| Chạy với dữ liệu của mình | [Native](../README.md#option-b--local-application-with-real-data) · [Docker local](Deployment.md) | Kiểm tra được phiên và phân biệt kho rỗng với lỗi API |
| Tạo Admin hoặc chuyển từ legacy | [Accounts](Accounts.md) | Đăng nhập được, quyền đọc và feedback đúng chủ |
| Đọc, tìm kiếm, chat hoặc tích hợp | [API v1](API.md) · [OpenAPI](../web/openapi.json) · [MCP](API.md#mcp-chỉ-đọc) | Contract khớp client và quyền của từng người dùng |
| Theo dõi đường đi của một bài | [Thu thập](Architecture/03_Runtime/knowledge_update_pipeline.md) · [Hỏi đáp](Architecture/03_Runtime/question_answering_pipeline.md) · [Digest](Architecture/03_Runtime/daily_digest_pipeline.md) | Truy được nguồn, phạm vi hiển thị và trạng thái chỉ mục |
| Sửa code | [Bản đồ repo](FolderStructure.md) · [Thiết kế](SDD/README.md) · [Kiến trúc](Architecture/README.md) · [Quyết định](DecisionLog/README.md) | Xác định được module, dữ liệu ảnh hưởng và test |
| Đưa một phiên bản qua CI | [Kiểm thử](SDD/12_Testing_Strategy.md) · [Quy trình phát hành](Operations/ReleaseChecklist.md) | Biết commit và image nào thực sự đã được kiểm tra |

## Vận hành trên máy riêng

1. Chọn đúng dữ liệu và mô hình trong [Deployment](Deployment.md), sau đó chuẩn bị [máy HTTPS cách ly](Operations/Runbook.md).
2. Đối chiếu [checklist production](Operations/ProductionChecklist.md), kiểm tra từ bên ngoài rồi xác minh quyền với tài khoản thử trên staging.
3. Theo dõi [sức khỏe và cửa sổ 24 giờ](Operations/Monitoring.md). Khi có lỗi, tra [ma trận sự cố](Operations/IncidentMatrix.md) và [phục hồi cách ly](Operations/BackupRestore.md).
4. Ghi bằng chứng theo [Release checklist](Operations/ReleaseChecklist.md). Giữ bản demo Netlify tách khỏi dữ liệu và tài khoản thật.

## Đọc tài liệu theo phiên bản

Tài liệu mô tả code **trong cùng checkout**. Chọn đúng branch hoặc tag khi tra cứu. SDD ghi yêu cầu, Architecture chỉ ra nơi thực thi và Decision Log giải thích các lựa chọn đã thay đổi. Tra kiểu dữ liệu trong OpenAPI, quyền tại [policy](../app/services/identity/policy.py), biến môi trường tại [cấu hình](Architecture/04_Operations/configuration.md). Không dùng cấu hình ví dụ làm bằng chứng đã triển khai.

Hướng dẫn thiết kế và API dùng tiếng Việt. README và các quy trình thao tác giữ tiếng Anh để đối chiếu trực tiếp với câu lệnh, log và tên màn hình.

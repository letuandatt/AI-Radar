# Kiến trúc tổng thể

```mermaid
flowchart TD
  S["Lịch hoặc CLI"] --> A["Acquisition"]
  A --> P["Processing"]
  P --> DB[(SQLite)]
  URL["Manual Add"] --> Save["ApplicationService"]
  Save --> DB
  Save --> Index["Qdrant và BM25"]
  DB --> Scope["Bài hợp lệ theo quyền"]
  Scope --> R["Retrieval"]
  Index --> R
  R --> QA["QA có trích dẫn"]
  DB --> D["Bản tin ngày"]
```

## Các nhánh ghi có kết quả khác nhau

[Processing](../../../app/pipelines/knowledge_update.py) ghi bài và yêu cầu cập nhật chỉ mục trong cùng giao dịch SQLite. Cuối lượt, [BatchIndexSync](../../../app/services/repository/index_sync.py) cập nhật BM25 và Qdrant. [Manual Add](../../../app/services/knowledge/manual_add_service.py) gọi ApplicationService có các bước đồng bộ vector và BM25. Sau một batch, phải kiểm tra riêng chỉ mục và kết quả xếp hạng của bài mới. [Chi tiết](../03_Runtime/data_flow.md).

## Các nhánh đọc có mục đích khác nhau

Duyệt bài và đọc digest chỉ cần dữ liệu lưu sẵn ở đường nghiệp vụ. Xếp hạng theo nghĩa cần embedding và vector. Chat còn cần mô hình sinh và bộ kiểm tra câu trả lời. Trạng thái readiness của cả hệ thống có thể không đạt dù một trang vẫn đọc được.

[Thành phần](building_blocks.md) · [Ràng buộc](constraints.md)

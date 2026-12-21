# Quan hệ giữa các quyết định

```mermaid
flowchart TD
  KO["ID và nguồn bài"] --> DB["SQLite"]
  DB --> ACL["Quyền theo nguồn"]
  DB --> Index["Từ khóa và vector"]
  ACL --> QA["QA và trích dẫn"]
  Index --> QA
  ACL --> Review["Duyệt digest"]
  Review --> Channels["Kênh và consent"]
  DB --> Restore["Backup và restore"]
  Restore --> Release["Nghiệm thu triển khai"]
```

## Kiểm tra ảnh hưởng trước khi sửa

- Thay [định danh bài](../02_System/knowledge_object.md) cần kiểm tra lại chỉ mục, phản hồi cũ, snapshot digest và trích dẫn.
- Thay [embedding](../05_Knowledge/embedding_model.md) cần đánh giá lại Qdrant, tìm hybrid, QA, MCP và khả năng đọc snapshot cũ.
- Thay [quyền web](../03_Architecture/web_access.md) cần đối chiếu quyền theo từng route, cache phiên và điều kiện duyệt. MCP có chính sách độc lập.
- Thay [lịch](../06_Infrastructure/scheduler.md) ảnh hưởng mốc chạy, đọc readiness, backup và lệnh thủ công của operator.
- Thay [quy trình triển khai](../06_Infrastructure/release_promotion.md) cần kiểm tra digest của hai image, dữ liệu ngoài máy và rollback.

[Chỉ mục](decision_index.md)

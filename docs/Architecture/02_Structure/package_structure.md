# Tổ chức package

## Từ entrypoint tới nghiệp vụ

- [app/main.py](../../../app/main.py) khởi động vòng đời. [core](../../../app/core) giữ registry, scheduler và hạ tầng dùng chung.
- [api](../../../app/api) nhận HTTP. [mcp](../../../app/mcp) có server và thiết lập riêng. [scripts](../../../scripts) chứa entrypoint CLI và các helper được chúng gọi.
- [pipelines](../../../app/pipelines) điều phối batch. [services](../../../app/services) chia theo nghiệp vụ, dùng [models](../../../app/models) cho kiểu chung và model riêng của từng nhóm.
- [storage](../../../app/storage) chứa adapter SQLite, BM25 và Qdrant dùng trong bootstrap. [integrations](../../../app/integrations) bao bọc các kết nối ngoài.

## Khi thêm trường mới vào bài

1. Xác định tên và giá trị thiếu trong model, DDL, đường ghi và đọc ngược.
2. Kiểm tra dữ liệu cũ. Phân biệt trường được lưu với trường có thể công khai.
3. Cập nhật browse, lọc, phạm vi, chỉ mục và citation nếu phụ thuộc trường này.
4. Duyệt hợp đồng HTTP và sinh client. Cập nhật mocks, giao diện và kiểm thử.

[Bản đồ repository](../../FolderStructure.md) · [Luồng phụ thuộc](dependency_rules.md)

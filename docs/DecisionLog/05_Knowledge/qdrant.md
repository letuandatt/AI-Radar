# Qdrant là chỉ mục vector

**Điều chỉnh · 1.0.0**

## Bối cảnh

Cần tìm ngữ nghĩa, quản lý ID và lọc ứng viên trên máy riêng.

## Quyết định hiện hành

Đặt collection knowledge_objects trong Qdrant. Profile triển khai ghim phiên bản 1.19.1, kết nối riêng qua TLS và API key. SQLite giữ quyền và bản ghi nghiệp vụ.

## Đánh đổi

Chủ host chịu trách nhiệm snapshot, dung lượng, cập nhật và kiểm tra ID. Khôi phục trên collection mới với đúng phiên bản, model và số chiều.

[Đối chiếu triển khai](../../Operations/BackupRestore.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

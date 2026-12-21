# Xác định ranh giới trước khi thay đổi

**Giữ nguyên · 1.0.0**

## Bối cảnh

Thay đổi cách ghi hoặc công bố dữ liệu có thể ảnh hưởng nhiều luồng cùng dùng một kho.

## Quyết định hiện hành

Xác định chủ dữ liệu, quyền, vòng đời và khả năng quay lui trước khi đổi. Ví dụ, khi thay embedding cần tạo collection tương thích và kiểm tra cả QA lẫn MCP.

## Đánh đổi

Tăng chi phí chuẩn bị với thay đổi lớn, giảm rủi ro phải sửa đồng thời nhiều nơi sau khi chuyển dữ liệu. Dùng sơ đồ có liên kết tới điểm nối thực tế.

[Đối chiếu triển khai](../../Architecture/Architecture_Scope.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

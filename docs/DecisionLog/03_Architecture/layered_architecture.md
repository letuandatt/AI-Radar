# Phân chia theo trách nhiệm

**Điều chỉnh · 1.0.0**

## Bối cảnh

Mô hình bốn tầng ban đầu giải thích luồng bài nhưng chưa thể hiện danh tính, vận hành và dịch vụ tương tác.

## Quyết định hiện hành

Giữ acquisition, processing, storage và consumption làm góc nhìn dữ liệu. Bootstrap kết nối adapter, service xử lý nghiệp vụ, route kiểm tra quyền và contract.

## Đánh đổi

Luồng ghi có thể cần kiểm tra phiên ngay trong giao dịch SQLite. Ép mọi phụ thuộc qua một tầng thuần túy sẽ gây khó cho việc bảo toàn tính nguyên tử.

[Đối chiếu triển khai](../../Architecture/02_Structure/dependency_rules.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

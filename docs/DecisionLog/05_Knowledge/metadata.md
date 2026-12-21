# Lọc trước khi xếp hạng

**Điều chỉnh · 1.0.0**

## Bối cảnh

Người đọc có bộ lọc riêng, còn chủ kho kiểm soát nguồn công khai. Kết quả có thể tiết lộ nguồn nội bộ nếu chỉ lọc ở giao diện.

## Quyết định hiện hành

Tạo tập ID từ nguồn được phép và điều kiện truy vấn. Truyền giới hạn tới các nhánh tìm kiếm, giữ bài hợp lệ khi trả kết quả.

## Đánh đổi

Phải trả rỗng nếu tập ID rỗng. Không diễn giải tập rỗng thành bỏ qua giới hạn. Kiểm thử cả truy vấn không khớp và bài đã xóa.

[Đối chiếu triển khai](../../../app/api/v1/routes.py) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

# Quyền web và nguồn công khai

**Bổ sung · 1.0.0**

## Bối cảnh

Khách cần mở trang tin ngay, trong khi thao tác cá nhân và quản trị phải được kiểm soát.

## Quyết định hiện hành

Kiểm tra phiên khi vào trang. Trên accounts, Guest và User dùng danh sách nguồn đã duyệt. Admin có phạm vi đọc rộng hơn. Phân quyền theo route và giữ phản hồi cá nhân độc lập.

## Đánh đổi

Danh sách nguồn trống che mọi bài với độc giả. Lỗi phiên dừng giao diện để tránh mở nhầm chế độ. Quyền web không cấp quyền cho MCP hay CLI.

[Đối chiếu triển khai](../../API.md#phiên-và-tài-khoản) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

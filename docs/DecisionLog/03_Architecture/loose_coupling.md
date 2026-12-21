# Tách hợp đồng khỏi adapter

**Giữ nguyên · 1.0.0**

## Bối cảnh

Web, job và kiểm thử cần dùng cùng quy tắc kể cả khi hạ tầng ngoài chưa có.

## Quyết định hiện hành

Gắn dịch vụ tại bootstrap, dùng model có kiểu và adapter riêng cho LLM, embedding, thông báo. Factory xuất schema có thể chạy mà không mở database.

## Đánh đổi

Dễ kiểm tra với các dịch vụ mô phỏng. Vẫn phải xác minh đặc thù provider như chiều vector, quyền gửi, timeout và hợp đồng callback trong môi trường phù hợp.

[Đối chiếu triển khai](../../Architecture/02_Structure/component_interaction.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

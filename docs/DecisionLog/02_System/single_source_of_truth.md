# SQLite giữ bản ghi nghiệp vụ

**Thay thế · 1.0.0**

## Bối cảnh

Thiết kế đầu đặt toàn bộ kho ở Qdrant. Tài khoản, consent, phản hồi, bản tin và giao nhận cần giao dịch, lịch sử và quan hệ theo ID.

## Quyết định hiện hành

SQLite quyết định bài nào còn hiệu lực, ai có quyền và kết quả nghiệp vụ. Qdrant phục vụ vector. BM25 là chỉ mục cục bộ có thể dựng lại.

## Đánh đổi

Một lần ghi có thể chưa cập nhật đủ hai chỉ mục. Phục hồi phải phối hợp SQLite với snapshot vector và trạng thái lịch. Kiểm tra ID mẫu thay vì chỉ đếm số điểm.

[Đối chiếu triển khai](../../Architecture/03_Runtime/data_flow.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

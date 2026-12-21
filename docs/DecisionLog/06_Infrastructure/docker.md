# Compose trên một máy

**Điều chỉnh · 1.0.0**

## Bối cảnh

Cần tái tạo môi trường mà vẫn giữ dữ liệu qua cập nhật. Chạy Python trên host và chạy nguyên stack cần hai cách gắn storage khác nhau.

## Quyết định hiện hành

Dùng image runtime và proxy, Qdrant riêng, hai volume bền vững. Native chỉ dùng override dev cho Qdrant. Triển khai HTTPS dùng cặp digest theo kiến trúc và manifest được duyệt.

## Đánh đổi

Tên project và đường dẫn ảnh hưởng bộ dữ liệu được chọn. Kiểm tra trước khi chuyển và giữ phiên bản cũ để quay lui. Mở nhiều replica cần giải quyết writer và lịch.

[Đối chiếu triển khai](../../Deployment.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

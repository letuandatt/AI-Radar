# Tách kiểm tra, phát hành và triển khai

**Bổ sung · 1.0.0**

## Bối cảnh

Một PR thành công chưa xác minh được cặp image của commit merge hoặc dữ liệu trên host đích.

## Quyết định hiện hành

Phát hành qua PR từ develop vào main. Triển khai thủ công theo SHA, kiểm tra Container validation, staging và phê duyệt. Production dùng lại digest đã chạy trên staging.

## Đánh đổi

Phải kiểm tra lại nếu SHA thay đổi. Tag chỉ chọn revision, không tự triển khai. Cần lưu bằng chứng tương ứng với từng kiến trúc và quyết định mở lưu lượng.

[Đối chiếu triển khai](../../Operations/ReleaseChecklist.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

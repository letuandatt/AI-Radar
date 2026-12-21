# 13 · Triển khai và nâng cấp

## Chọn đúng môi trường

| Mục đích | Cấu hình | Lưu trữ |
| --- | --- | --- |
| Xem nhanh | Vite mock | Dữ liệu mẫu trong trình duyệt |
| Phát triển native | Python và Vite trên host, Qdrant dùng override dev | SQLite và BM25 trên host, `./qdrant_storage` |
| Đánh giá Docker | [Compose gốc](../../docker-compose.yml) | Hai volume có tên, proxy cùng origin, tài khoản được kích hoạt |
| Staging hoặc production đã duyệt | [Compose HTTPS](../../docker-compose.prod.yml) ghép với file gốc | Cặp image theo digest, kho riêng từng host, Qdrant TLS có khóa |

## Từ code đến máy đích

1. Tích hợp thay đổi vào `develop`, kiểm tra Quality. Release dùng Pull Request từ `develop` vào `main`. Xem các job bắt buộc trên PR.
2. Xác định chính xác SHA cần triển khai. Chạy Container validation cho SHA đó, kể cả khi bộ lọc đường dẫn bỏ qua thay đổi tài liệu.
3. [Approved deployment](../../.github/workflows/deploy.yml) chạy thủ công. Staging tạo cặp image đa kiến trúc và artifact `staged-pair`. Đối chiếu manifest, chữ ký và host trước khi nhận.
4. Nếu merge tạo SHA mới, staging phải chạy lại trên SHA mới. Production cần `main`, tag ổn định trỏ đúng SHA và ID lượt staging thành công tương ứng. Dùng lại digest đã thử.
5. Xác minh storage, HTTPS, quyền, backup, tải và phương án rollback. Chỉ mở lưu lượng theo quyết định riêng của người vận hành.

## Lỗi chuyển phiên bản

Giữ stack cũ dừng nhưng còn nguyên trạng. Khi schema và embedding tương thích, có thể rollback cặp image. Với mất dữ liệu hoặc không tương thích, chuyển sang [phục hồi cách ly](../Operations/BackupRestore.md). Nếu lần đầu rời native 0.8.0 cần quay về, chỉ dùng bộ code, cấu hình và dữ liệu đã đóng băng tương ứng.

[Cài Docker](../Deployment.md) · [Thao tác trên host](../Operations/Runbook.md) · [Checklist](../Operations/ReleaseChecklist.md)

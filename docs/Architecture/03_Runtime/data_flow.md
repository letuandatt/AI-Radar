# Dòng dữ liệu và tính nhất quán

## Theo dõi một bài

| Mốc | Định danh hoặc dữ liệu cần đối chiếu |
| --- | --- |
| Thu thập | Nguồn, URL, ID ngoài và thời điểm |
| Xử lý | Checkpoint theo bài, trạng thái lọc, lỗi trích xuất và nội dung chuẩn hóa |
| SQLite | ID bài, `external_id`, `content_hash`, thời gian và `deleted_at` |
| Chỉ mục | Điểm Qdrant cùng ID, đúng kích thước vector. BM25 chứa tài liệu có thể tìm bằng từ đặc trưng |
| API | ID hợp lệ cho người gọi, bài có thể xem qua chi tiết và kết quả tìm |
| Trích dẫn | Nhãn K trong lần hỏi trỏ về ID nguồn được phép |
| Digest | ID bằng chứng và snapshot duyệt còn hiệu lực cho ngày đó |

## Ba trạng thái có thể khác nhau

- **Có trong feed.** [Browse](../../../app/services/repository/browse_service.py) đọc SQLite trong phạm vi người dùng. Có bài trong feed chưa đảm bảo tìm theo nghĩa được.
- **Tìm được theo từ khóa.** Khi thiếu file BM25, [initializer](../../../app/services/repository/initializer.py) có thể dựng từ tiêu đề và văn bản trong SQLite. Khi đã có file, startup nạp file hiện hữu. Khởi động lại không đảm bảo làm mới một index cũ.
- **Tìm được theo vector.** Xác nhận đúng collection, model, ID và mẫu truy vấn. [VectorSyncService](../../../app/services/vector/sync_service.py) là dịch vụ Python. Tác vụ cập nhật chỉ gửi bài mới hoặc thay đổi còn trong hàng đợi. Bài cũ đã có trước khi nâng cấp cần được kiểm tra riêng.

## Xử lý lệch chỉ mục

Đóng nguồn ghi và bảo vệ snapshot. Trên bản sao cách ly, đối chiếu ID công khai và nội bộ cũng như tổng số. Kiểm tra riêng `keyword`, `vector` rồi `hybrid`. Chỉ dựng BM25 từ SQLite tin cậy. Với Qdrant, dùng snapshot cùng mốc hoặc quy trình tái lập chỉ mục đã kiểm tra ở môi trường riêng. Không chuyển đổi model trực tiếp trên collection cũ.

Trước tiên, kiểm tra `SELECT COUNT(*) FROM pending_index_updates` trên kho đã nâng cấp. Nếu có việc tồn, sửa kết nối rồi chạy lại lượt cập nhật bình thường. Khi thiếu vector của dữ liệu cũ hoặc file BM25 hỏng, dùng [CLI phục hồi](../../../scripts/rebuild_embeddings.py) với cấu hình của đúng kho. Dừng tiến trình ghi, giữ Qdrant và dịch vụ embedding khả dụng, sao lưu và kiểm tra chi phí trước khi áp dụng.

```bash
python -m scripts.rebuild_embeddings --dry-run
python -m scripts.rebuild_embeddings --apply --batch-size 32
```

Mặc định lệnh chỉ đếm bài chưa xóa trong SQLite ở chế độ chỉ đọc. `--apply` dựng BM25 từ toàn bộ bài còn hiệu lực và gửi nội dung cho provider embedding theo lô từ 1 đến 96 bài. BM25 có thể gộp nội dung trùng hash. Lệnh giữ nguyên các điểm Qdrant ngoài tập đang xử lý, không dọn vector mồ côi. Nếu lỗi giữa chừng, các lô đã ghi vẫn còn. Khắc phục lỗi rồi chạy lại `--apply` để bao phủ cả dữ liệu cũ. So sánh ID và truy vấn mẫu trước khi mở lại dịch vụ.

[Kiểm tra sau phục hồi](../../Operations/BackupRestore.md) · [Lược đồ](../../SDD/07_Data_Model.md)

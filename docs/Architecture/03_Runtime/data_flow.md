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
- **Tìm được theo vector.** Xác nhận đúng collection, model, ID và mẫu truy vấn. [VectorSyncService](../../../app/services/vector/sync_service.py) là dịch vụ Python. `scripts/rebuild_embeddings.py` hiện trống, chưa có CLI dựng lại vector ở đường dẫn này.

## Xử lý lệch chỉ mục

Đóng nguồn ghi và bảo vệ snapshot. Trên bản sao cách ly, đối chiếu ID công khai và nội bộ cũng như tổng số. Kiểm tra riêng `keyword`, `vector` rồi `hybrid`. Chỉ dựng BM25 từ SQLite tin cậy. Với Qdrant, dùng snapshot cùng mốc hoặc quy trình tái lập chỉ mục đã kiểm tra ở môi trường riêng. Không chuyển đổi model trực tiếp trên collection cũ.

[Kiểm tra sau phục hồi](../../Operations/BackupRestore.md) · [Lược đồ](../../SDD/07_Data_Model.md)

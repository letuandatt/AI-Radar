# Thu thập và cập nhật kho

## Chọn đường chạy

| Đường chạy | Công việc thực tế |
| --- | --- |
| `python -m app.main` | Dựng runtime. Nếu lịch bật, đăng ký `acquisition_pipeline`, kiểm tra khoảng mỗi 60 giây |
| `ACQUISITION_RUN_ON_STARTUP=true` | Khi lịch được bật, chạy thêm bước thu thập ngay lúc khởi động. Lời gọi riêng này không đi qua toàn bộ job xử lý |
| Job đến hạn | Thu thập. Khi `KNOWLEDGE_UPDATE_ENABLED=true`, xử lý bài mới và thử lại các yêu cầu lập chỉ mục còn tồn |
| `python -m scripts.update_knowledge` | Đọc nguồn hoặc dữ liệu đầu vào, xử lý và chạy phân tích. Có thể chỉ chạy phân tích |
| Manual Add | Nhận một URL, dùng Groq, lưu và thử đồng bộ chỉ mục, phân tích và chấm điểm |
| GitHub Actions Knowledge Update | Chạy thủ công với `--dry-run`, không nạp tin vào kho của máy vận hành |

### Lịch thực thi

[Scheduler](../../../app/core/scheduler.py) dùng ngày giờ của tiến trình, mặc định đến hạn từ 06:00. [Vòng chạy](../../../app/core/application.py) đánh dấu lần chạy **trước** khi gọi job và ghi mốc thành công riêng. Lỗi giữa chừng không tự chạy lại mỗi phút. Nếu file trạng thái bị mất, cơ chế chống chạy lại có thể mất hiệu lực. Không khởi động hai chủ lịch trên một kho.

### Bên trong batch

1. [Acquisition](../../../app/pipelines/acquisition.py) đọc RSS, commit và issue GitHub, tài nguyên Hugging Face cùng nguồn discovery được bật. Xem thống kê từng nguồn khi số bài bằng 0.
2. [Knowledge update](../../../app/pipelines/knowledge_update.py) chuẩn bị tập đầu vào, nối cleaner, standardizer, mapper, validator và relevance gate. Các bước trước LLM có thể loại bài.
3. [Processing](../../../app/pipelines/processing.py) trích xuất metadata theo batch, theo dõi checkpoint và lắp ráp bài. [Assembler](../../../app/services/knowledge/object_assembler.py) lưu bài và yêu cầu lập chỉ mục theo ID gốc vào SQLite.
4. [BatchIndexSync](../../../app/services/repository/index_sync.py) dựng lại BM25 một lần khi có việc, thay file nguyên tử và upsert vector theo lô. Lỗi đồng bộ khiến job báo thất bại hoặc CLI báo `partial` với mã 1. Xem `index_sync_failed` trong metrics. Lượt cập nhật sau thử lại phần còn tồn ngay cả khi nguồn không trả bài mới. Không cần xóa checkpoint hay trích xuất lại.
5. [CLI](../../../scripts/update_knowledge.py) còn chạy phân tích, nhóm và phát hiện mẫu. Luồng này không tự hoàn tất tất cả các đầu vào của [digest](daily_digest_pipeline.md).

### Ví dụ an toàn

```bash
python -m scripts.update_knowledge --dry-run --max-articles 5 --limit 5
python -m scripts.update_knowledge --analysis-only --skip-content --dry-run
```

`update_knowledge --dry-run` kiểm tra tham số và in kế hoạch ngay cả trên runner sạch. Lệnh này không đọc `.env`, tệp đầu vào hay kho dữ liệu. Khi chạy thật, chuẩn bị [file .env native](../../../README.md#configure-the-backend) và kiểm tra kết nối riêng.

Trước khi chạy thật, dừng writer cạnh tranh, kiểm tra nguồn, model, đường dẫn DB và chi phí. `--input-json` nhận danh sách RawArticle, loại trừ `--analysis-only`. `--max-articles` giới hạn số bài được chọn sau thu thập, `--limit` giới hạn phân tích nội dung mới. Các bước tổng hợp có thể gọi thêm mô hình.

Kiểm tra [dữ liệu và chỉ mục](data_flow.md) sau mỗi lần chạy. Một ngày có job thành công vẫn có thể không có bài mới.

# Thu thập và cập nhật kho

## Chọn đường chạy

| Đường chạy | Công việc thực tế |
| --- | --- |
| `python -m app.main` | Dựng runtime. Nếu lịch bật, đăng ký `acquisition_pipeline`, kiểm tra khoảng mỗi 60 giây |
| `ACQUISITION_RUN_ON_STARTUP=true` | Khi lịch được bật, chạy thêm bước thu thập ngay lúc khởi động. Lời gọi riêng này không đi qua toàn bộ job xử lý |
| Job đến hạn | Thu thập. Khi `KNOWLEDGE_UPDATE_ENABLED=true` và có bài, chuyển sang processing |
| `python -m scripts.update_knowledge` | Đọc nguồn hoặc dữ liệu đầu vào, xử lý và chạy phân tích. Có thể chỉ chạy phân tích |
| Manual Add | Nhận một URL, dùng Groq, lưu và thử đồng bộ chỉ mục, phân tích và chấm điểm |
| GitHub Actions Knowledge Update | Chạy thủ công với `--dry-run`, không nạp tin vào kho của máy vận hành |

### Lịch thực thi

[Scheduler](../../../app/core/scheduler.py) dùng ngày giờ của tiến trình, mặc định đến hạn từ 06:00. [Vòng chạy](../../../app/core/application.py) đánh dấu lần chạy **trước** khi gọi job và ghi mốc thành công riêng. Lỗi giữa chừng không tự chạy lại mỗi phút. Nếu file trạng thái bị mất, cơ chế chống chạy lại có thể mất hiệu lực. Không khởi động hai chủ lịch trên một kho.

### Bên trong batch

1. [Acquisition](../../../app/pipelines/acquisition.py) đọc RSS, commit và issue GitHub, tài nguyên Hugging Face cùng nguồn discovery được bật. Xem thống kê từng nguồn khi số bài bằng 0.
2. [Knowledge update](../../../app/pipelines/knowledge_update.py) chuẩn bị tập đầu vào, nối cleaner, standardizer, mapper, validator và relevance gate. Các bước trước LLM có thể loại bài.
3. [Processing](../../../app/pipelines/processing.py) trích xuất metadata theo batch, theo dõi checkpoint và lắp ráp bài. [Assembler](../../../app/services/knowledge/object_assembler.py) dùng SQLite store. Không tự suy ra Qdrant và BM25 đã có mọi bài mới.
4. [CLI](../../../scripts/update_knowledge.py) còn chạy phân tích, nhóm và phát hiện mẫu. Luồng này không tự hoàn tất tất cả các đầu vào của [digest](daily_digest_pipeline.md).

### Ví dụ an toàn

```bash
python -m scripts.update_knowledge --dry-run --max-articles 5 --limit 5
python -m scripts.update_knowledge --analysis-only --skip-content --dry-run
```

`update_knowledge --dry-run` nạp Settings trước khi in kế hoạch. Từ checkout mới, chuẩn bị [file .env native](../../../README.md#configure-the-backend) trước. Kể cả khi không dùng khóa, cần khai báo `COHERE_API_KEY=`, `QDRANT_API_KEY=` và `QDRANT_URL=http://127.0.0.1:6333`. Lệnh này không kết nối Qdrant hay gọi mô hình.

Trước khi chạy thật, dừng writer cạnh tranh, kiểm tra nguồn, model, đường dẫn DB và chi phí. `--input-json` nhận danh sách RawArticle, loại trừ `--analysis-only`. `--max-articles` giới hạn số bài được chọn sau thu thập, `--limit` giới hạn phân tích nội dung mới. Các bước tổng hợp có thể gọi thêm mô hình.

Kiểm tra [dữ liệu và chỉ mục](data_flow.md) sau mỗi lần chạy. Một ngày có job thành công vẫn có thể không có bài mới.

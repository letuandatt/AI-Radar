# 08 · Thiết kế module

Các liên kết dưới đây trỏ vào code đang được nối từ [application](../../app/core/application.py) và [bootstrap](../../app/services/repository/bootstrap.py). Để lần theo một thao tác từ UI đến DB, xem [bản đồ theo tính năng](../Architecture/02_Structure/source_mapping.md).

## Nạp và xử lý bài

| Thành phần | Đầu vào và kết quả | Điểm cần kiểm tra |
| --- | --- | --- |
| [Acquisition](../../app/pipelines/acquisition.py) | Registry nguồn và cấu hình thành tập bài cùng kết quả nguồn | Phân biệt nguồn lỗi và nguồn không có bài mới |
| [Knowledge update](../../app/pipelines/knowledge_update.py) | Chuyển kết quả thu thập sang pipeline xử lý | Chế độ chỉ thu thập không đảm bảo đã tạo bài |
| [Processing](../../app/pipelines/processing.py) | Bài thô thành kết quả xử lý, số tạo mới, cập nhật và lỗi | Xem checkpoint và từng loại lỗi trước khi chạy lại |
| [Cleaning](../../app/services/cleaning), [normalization](../../app/services/normalization) | Kiểm tra đầu vào, phát hiện trùng và chuẩn hóa trường nguồn | Giữ thông tin nguồn và thời điểm gốc |
| [Relevance gate](../../app/services/filtering/relevance_gate.py) | Quy tắc xác định trước khi gọi LLM | Bài bị loại theo chính sách khác với lỗi provider |
| [Extraction](../../app/services/extraction) | Làm sạch nội dung đưa vào prompt và xác minh metadata | Dữ liệu bài do bên ngoài cung cấp, không được cấp quyền thực thi |
| [Manual Add](../../app/services/knowledge/manual_add_service.py) | URL và tiêu đề tùy chọn thành kết quả lưu, chỉ mục, phân tích và điểm | Chỉ dùng Groq cho các bước LLM. Kiểm tra từng trạng thái riêng |

## Tri thức và phân tích

- [Knowledge](../../app/services/knowledge) lắp ráp và kiểm tra bản ghi. [ApplicationService](../../app/services/app_service.py) phối hợp thao tác kho. [RepositoryAccessService](../../app/services/repository/access_service.py) cung cấp truy vấn cho các dịch vụ đọc.
- [Analysis](../../app/services/analysis/service.py) phân tích một bài hoặc batch, nhóm các bài cùng chủ đề và phát hiện mẫu. CLI dùng cửa sổ mặc định 7 ngày cho nhóm và 30 ngày cho mẫu.
- [Trend](../../app/services/trend) nhận diện và xếp hạng xu hướng. [Importance](../../app/services/importance) tạo điểm theo chính sách. [Intelligence](../../app/services/intelligence) có bước tạo insight, soạn và tinh chỉnh tài liệu. Đây là các bước riêng với điều kiện đầu vào riêng.
- [Digest](../../app/services/digest/generator.py) chọn ứng viên từ dữ liệu lưu sẵn. Thiếu tài liệu đã tinh chỉnh, phân tích hoặc điểm có thể chặn tạo bản mới. [Notification](../../app/services/notification) giữ lịch sử giao nhận và xử lý kênh.

## Phục vụ truy vấn

| Thành phần | Trách nhiệm |
| --- | --- |
| [Browse](../../app/services/repository/browse_service.py) | Đọc trang và xác định ID ứng viên theo phạm vi, lọc, thời gian |
| [Retrieval](../../app/services/retrieval/retrieval_service.py) | Chọn keyword, vector hoặc hybrid và chuẩn hóa kết quả |
| [SemanticSearcher](../../app/services/qa/semantic_searcher.py) | Tính tập hợp lệ, ghim bài nếu có và chọn ứng viên cho QA |
| [RAGExecutor](../../app/services/qa/rag_executor.py) | Phân tích câu hỏi, chọn ngữ cảnh, gọi mô hình và xác minh câu trả lời |
| [ChatService](../../app/services/qa/chat_service.py) | Đóng gói phản hồi và trích dẫn cho JSON hoặc SSE |
| [Identity](../../app/services/identity) | Quyền, phiên, hạn mức, khôi phục, duyệt và đồng ý nhận email |
| [PersonalFeedback](../../app/services/feedback/personal.py) | Áp lựa chọn của đúng tài khoản lên bài còn được đọc |

## Giao diện và vận hành

[SessionGate](../../web/src/pages/auth/SessionGate.tsx) lấy phiên trước khi dựng trang. [App](../../web/src/App.tsx) định tuyến và [Admin](../../web/src/pages/admin/Admin.tsx) tách màn hình quản trị. [HealthService](../../app/services/ops/health.py) lấy mẫu nền. [MetricsRegistry](../../app/core/metrics.py) thống kê trong tiến trình. CLI vận hành dùng manifest và kiểm tra riêng, không lấy quyền từ phiên trình duyệt.

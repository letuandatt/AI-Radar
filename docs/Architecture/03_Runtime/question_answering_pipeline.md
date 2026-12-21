# Từ câu hỏi đến trích dẫn

## Nhận câu hỏi

[Chat API](../../../app/api/v1/chat.py) nhận `query`, `conversation_id` tùy chọn và `context_knowledge_id` nếu ghim bài. Trong accounts, cần quyền `chat.ask`. Backend kiểm tra câu hỏi và bài ghim trước khi [nhận một lượt quota](../../../app/services/identity/quota.py). Không gửi lại tự động sau lỗi mạng vì có thể đã trừ lượt.

## Truy xuất và xếp hạng

1. [QueryAnalyzer](../../../app/services/qa/query_analyzer.py) chuẩn hóa truy vấn. Với một số lỗi mô hình hoặc xác thực đầu ra, fallback dùng câu gốc và từ khóa cục bộ.
2. [SemanticSearcher](../../../app/services/qa/semantic_searcher.py) kết hợp phạm vi nguồn và bộ lọc thành tập ID được phép. Khi ghim, giữ bài đó ở vị trí đầu và có thể bổ sung bài liên quan.
3. [FusionRetriever](../../../app/services/retrieval/fusion_retriever.py) kết hợp thứ hạng BM25 và vector bằng RRF. Điểm của mỗi nhánh phụ thuộc vị trí trong danh sách. Bộ trộn còn xét độ mới và trùng nội dung.
4. [RankingService](../../../app/services/qa/ranking.py) xếp lại ứng viên cho câu hỏi. [ContextSelector](../../../app/services/qa/context_selector.py) giữ ID khác nhau. Khi mọi điểm không dương, selector có thể giữ một ứng viên đầu tiên.

| Giới hạn mặc định trong [QAConfig](../../../app/config/qa.py) | Giá trị |
| --- | ---: |
| Độ dài câu hỏi | 1.000 ký tự |
| Top-k QA mặc định / tối đa | 8 / 20 |
| Trọng số liên quan / độ mới | 0,75 / 0,25 |
| Bài mỗi nguồn / tổng số bài trong ngữ cảnh | 2 / 8 |
| Ký tự mỗi bài / tổng ngữ cảnh | 2.000 / 12.000 |

Top-k QA khác tham số ở endpoint tìm kiếm trực tiếp.

## Sinh và trả kết quả

[RAGExecutor](../../../app/services/qa/rag_executor.py) dựng ngữ cảnh, kiểm tra giới hạn, tạo prompt và xác minh câu trả lời. [Validator](../../../app/services/qa/answer_validator.py) kiểm tra ID và dấu trích dẫn. Thiếu bằng chứng có thể trả `grounded=false`. Kết quả sai định dạng hoặc dịch vụ hỏng có thể trả lỗi.

[ChatService](../../../app/services/qa/chat_service.py) cung cấp JSON hoặc SSE. SSE phát meta, chia văn bản đã kiểm tra thành phần nhỏ rồi kết thúc bằng done hoặc error. Khi quyền bị thu hồi giữa chừng, client phải bỏ phần tạm và tải lại phiên. [Hợp đồng HTTP](../../API.md#hỏi-đáp-theo-nguồn).

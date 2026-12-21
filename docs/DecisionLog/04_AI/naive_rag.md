# Truy xuất hybrid và kiểm tra trích dẫn

**Thay thế · 1.0.0**

## Bối cảnh

Tìm thuần vector có thể bỏ sót tên repo, ký hiệu model và chuỗi kỹ thuật chính xác.

## Quyết định hiện hành

QA kết hợp BM25 và Qdrant theo RRF, xét độ mới và đa dạng nguồn, lọc ID, giới hạn ngữ cảnh và xác minh trích dẫn. API cũng hỗ trợ từng phương thức riêng.

## Đánh đổi

Cần giữ hai chỉ mục tương thích và đo chất lượng trên cùng tập câu hỏi. Luồng do backend điều phối giúp kiểm tra quyền trước khi gọi mô hình.

[Đối chiếu triển khai](../../Architecture/03_Runtime/question_answering_pipeline.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

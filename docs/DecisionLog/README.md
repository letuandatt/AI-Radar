# Nhật ký quyết định AI-Radar

Dùng [chỉ mục quyết định](08_Decision_Map/decision_index.md) để tra lý do chọn một thiết kế. [Bản đồ phụ thuộc](08_Decision_Map/dependency_graph.md) chỉ các phần cần kiểm tra khi đổi quyết định.

## Những thay đổi quan trọng từ thiết kế ban đầu

| Chủ đề | Lựa chọn đang áp dụng |
| --- | --- |
| Kho dữ liệu | [SQLite giữ bản ghi, Qdrant và BM25 phục vụ tìm kiếm](02_System/single_source_of_truth.md) |
| Hỏi đáp | [Hybrid và kiểm tra trích dẫn](04_AI/naive_rag.md) |
| Model | [Ollama hoặc Groq](04_AI/groq.md), [embedding độc lập](05_Knowledge/embedding_model.md) |
| Phân phối | [Web theo quyền](03_Architecture/web_access.md), [OA tùy chọn](06_Infrastructure/zalo_oa.md) |
| Lịch và triển khai | [Lịch trên máy giữ dữ liệu](06_Infrastructure/scheduler.md), [phát hành qua PR](06_Infrastructure/release_promotion.md) |

[Mục đích](01_Introduction/purpose.md) · [Cách đọc](01_Introduction/how_to_read.md) · [Trung tâm tài liệu](../README.md)

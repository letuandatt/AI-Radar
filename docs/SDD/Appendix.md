# Phụ lục · Thuật ngữ và điểm tra cứu

| Thuật ngữ | Nghĩa trong AI-Radar |
| --- | --- |
| RawArticle | Dữ liệu đầu vào trước chuẩn hóa |
| KnowledgeObject | Bài chuẩn hóa có ID, nguồn, nội dung và metadata |
| ReadScope | Tập nguồn được phép đọc theo ngữ cảnh của người yêu cầu |
| BM25 | Xếp hạng từ khóa trên chỉ mục cục bộ |
| Embedding | Vector cho tài liệu hoặc truy vấn, phải tương thích collection |
| Hybrid / RRF | Kết hợp thứ hạng nhiều danh sách theo Reciprocal Rank Fusion |
| RAG | Truy xuất bằng chứng rồi tạo và kiểm tra câu trả lời |
| K1, K2 | Nhãn trích dẫn trong một lượt hỏi. ID kho vẫn nằm trong dữ liệu citation |
| E, P, B | Bí danh tạm cho bằng chứng, mẫu và khối nội dung trong từng yêu cầu mô hình |
| Digest | Bản tin theo ngày, có thể đã lưu nhưng chưa công khai hoặc chưa gửi |
| Consent / suppression | Đồng ý nhận thư và điều kiện chặn gửi, phải đối chiếu cả hai |
| MCP | Giao thức phục vụ công cụ chỉ đọc trong tiến trình riêng |
| Liveness / readiness | Tiến trình trả lời được và mức sẵn sàng của phụ thuộc |
| SHA / image digest | Định danh commit và định danh nội dung image. Ghi riêng cho từng kiến trúc |
| Snapshot | Bản chụp tại một thời điểm. Bản chụp Qdrant chưa bao gồm dữ liệu tài khoản |
| Recovery point | Mốc dữ liệu có thể phục hồi đã kiểm chứng. Đối soát các thay đổi sau mốc đó |

## Cách tra cứu khi có khác biệt

- Xem [model](../../app/models), [schema](../../app/storage/knowledge) và [OpenAPI](../../web/openapi.json) ở cùng commit.
- So sánh [config](../Architecture/04_Operations/configuration.md) với thiết lập runtime đã lọc bí mật.
- Đối chiếu [kiểm thử](12_Testing_Strategy.md) và [nhật ký quyết định](../DecisionLog/README.md) để hiểu các hành vi đã thay đổi.

[Quay lại SDD](README.md) · [Trung tâm tài liệu](../README.md)

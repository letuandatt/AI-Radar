# Kiến trúc AI-Radar

Bốn góc nhìn về cùng hệ thống. Mỗi mục liên kết đến code hoặc hướng dẫn kiểm chứng ở cùng phiên bản.

| Cần biết | Bắt đầu ở |
| --- | --- |
| Ai sử dụng và đâu là ranh giới tin cậy? | [01 · Nền tảng](01_Foundation/README.md) |
| Cần sửa module nào, ảnh hưởng tới đâu? | [02 · Cấu trúc](02_Structure/README.md) |
| Dữ liệu đi đâu khi một thao tác diễn ra? | [03 · Khi chạy](03_Runtime/README.md) |
| Cấu hình, giám sát và khôi phục thế nào? | [04 · Vận hành](04_Operations/README.md) |

## Các tình huống thường gặp

- **Trang trống sau đăng nhập** — kiểm tra [phiên và phạm vi đọc](03_Runtime/sequence_diagrams.md), sau đó đối chiếu [nguồn và chỉ mục](03_Runtime/data_flow.md).
- **Có bài nhưng chat thiếu nguồn** — theo [luồng QA](03_Runtime/question_answering_pipeline.md) từ quyền đọc đến xếp hạng.
- **Đã có digest nhưng chưa nhận thư** — phân biệt [snapshot, duyệt và giao nhận](03_Runtime/daily_digest_pipeline.md).
- **Chạy được local nhưng không qua staging** — so sánh [topology](04_Operations/deployment_view.md) và [điều kiện nghiệm thu](../Operations/ProductionChecklist.md).

[Phạm vi kiến trúc](Architecture_Scope.md) · [SDD](../SDD/README.md) · [Quyết định](../DecisionLog/README.md) · [Tài liệu chính](../README.md)

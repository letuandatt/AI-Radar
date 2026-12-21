# Các khối chức năng

| Khối | Hợp đồng chính | Bằng chứng đầu ra |
| --- | --- | --- |
| Thu thập | Registry và fetcher theo nguồn | `AcquisitionResult` gồm bài và trạng thái nguồn |
| Xử lý | Làm sạch, chuẩn hóa, lọc, trích xuất | `ProcessingResult` và bài đã lưu |
| Kho | Truy cập SQLite và đồng bộ chỉ mục theo đường ghi | ID, hash, kết quả từng chỉ mục |
| Phân tích | Phân tích bài, nhóm, mẫu, xu hướng và tính điểm | Bản ghi phân tích, điểm, insight và tài liệu tổng hợp |
| Tiêu thụ | Browse, retrieval, QA, digest | Trang bài, danh sách xếp hạng, trích dẫn, snapshot |
| Danh tính | Kiểm tra phiên, quyền, quota và phạm vi nguồn | Principal, ReadScope và quyết định cho phép |
| Kênh ngoài | Thư, OA, công cụ MCP | Biên nhận giao nhận hoặc dữ liệu chỉ đọc đã lọc |
| Vận hành | Probe, metrics, sao lưu, xác nhận phiên bản | Báo cáo đã lọc, receipt và trạng thái phục hồi |

## Ví dụ phân tách lỗi

Nếu một nguồn không trả dữ liệu, xem kết quả acquisition. Nếu có bài nhưng không có kết quả keyword, kiểm tra phạm vi đọc và BM25. Nếu câu trả lời bị từ chối dù retrieval thành công, kiểm tra giới hạn ngữ cảnh và tính hợp lệ của trích dẫn. Mỗi ca cần một phép kiểm tra riêng.

[Điểm nối trong code](../02_Structure/module_responsibilities.md)

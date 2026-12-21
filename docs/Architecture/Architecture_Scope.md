# Phạm vi kiến trúc

Tài liệu áp dụng cho bản ứng viên 1.0.0 trong checkout này. Mô hình chính là backend Python theo module với kho bền vững trên một máy, web cùng origin và công cụ ngoài vòng đời HTTP.

## Đơn vị và trách nhiệm

| Đơn vị | Chủ sở hữu trạng thái | Phạm vi |
| --- | --- | --- |
| Web client | Trình duyệt | Cache hiển thị, lựa chọn giao diện, trạng thái hội thoại tạm |
| Ứng dụng | Một tiến trình Python | Registry, lịch, dịch vụ đọc ghi, worker tùy chọn và metrics trong tiến trình |
| Dữ liệu | Host của môi trường | SQLite, WAL, Qdrant, BM25, checkpoint, sổ giao nhận |
| Tác vụ độc lập | Người vận hành | CLI batch, MCP chỉ đọc, sao lưu và phục hồi |
| Kiểm tra và triển khai | GitHub Actions cùng máy đích | Kiểm tra code, image, nguồn gốc và phê duyệt từng bước |

## Giới hạn của sơ đồ

Mũi tên mô tả dữ liệu hoặc lời gọi, không tự hàm ý giao dịch nguyên tử hay đồng bộ tức thì. Sơ đồ nêu quan hệ giữa dịch vụ, không yêu cầu một container cho từng module. Tính năng bị tắt vẫn có thể xuất hiện trong sơ đồ nếu có điểm tích hợp.

[SDK và adapter](../SDD/09_External_Integrations.md) nằm ở ranh giới. Môi trường nhà cung cấp, nhà mạng, hạ tầng cloud cụ thể và bản demo Netlify nằm ngoài quyền quản lý của ứng dụng. [Bằng chứng phát hành](../Operations/ReleaseChecklist.md) cần được thu trên môi trường sẽ vận hành.

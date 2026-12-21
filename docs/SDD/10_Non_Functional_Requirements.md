# 10 · Yêu cầu phi chức năng

## Tiêu chí có thể kiểm tra

| Thuộc tính | Điều kiện | Cách quan sát |
| --- | --- | --- |
| Sẵn sàng | API sống, mẫu nền còn mới, phụ thuộc thiết yếu đạt | [Monitoring](../Operations/Monitoring.md#triage), kiểm tra cả HTTP và trường `status` |
| Kiểm soát tải | Giới hạn kích thước body, độ dài câu hỏi, số ứng viên, tần suất và quota | [API](../API.md), [QAConfig](../../app/config/qa.py) |
| Toàn vẹn | Bài, ID mẫu, chủ sở hữu, chỉ mục, thời điểm snapshot và lược đồ khớp | [Production checklist](../Operations/ProductionChecklist.md) |
| Có thể khôi phục | Phục hồi vào nơi mới, vô hiệu hóa phiên, dựng lại chỉ mục và thử đọc lại | [Backup và restore](../Operations/BackupRestore.md) |
| Riêng tư | Không ghi token, cookie, email hoặc prompt vào báo cáo vận hành | [Chính sách log](../Architecture/04_Operations/logging.md) |
| Tương thích | Phiên bản API, package, client và cặp image cùng bản dựng | [Chiến lược kiểm thử](12_Testing_Strategy.md) |

## Độ trễ và sức chứa

[Verifier](../../scripts/verify_production.py) cảnh báo chậm ở các mốc health 1 giây, ready 10 giây, retrieval 2 giây và chat 30 giây. Với `--strict`, cảnh báo chặn bước xác nhận. Đây là ngưỡng kiểm tra từng yêu cầu. Để suy ra p50 hoặc p95 cần nhiều mẫu tương đương, số lượng, cấu hình và khoảng thời gian rõ ràng.

Trước khi chọn hạ tầng, giữ ổn định SHA, model, volume và tải đại diện tối thiểu 24 giờ. Ghi RAM nền và đỉnh, CPU, dung lượng tăng, lỗi, tình trạng lịch, token và egress. Đo riêng thời gian phục hồi cùng khoảng thay đổi sau snapshot. Chưa có SLO hay cam kết mất dữ liệu tối đa được xác nhận.

# Đặt lịch cạnh kho bền vững

**Thay thế · 1.0.0**

## Bối cảnh

Đề xuất ban đầu giao cron cho GitHub Actions. Runner tạm không sở hữu SQLite, trạng thái lịch hoặc volume của ứng dụng.

## Quyết định hiện hành

Đăng ký acquisition trong tiến trình trên host và giữ mốc chạy theo ngày. Schedule CLI digest riêng khi được phép. Hai workflow batch chỉ nhận dispatch thủ công với dry-run.

## Đánh đổi

Máy phải hoạt động và giữ được trạng thái qua restart. Kiểm tra mốc thành công riêng với mốc bắt đầu. Không tự khởi chạy job thứ hai khi chưa đối chiếu.

[Đối chiếu triển khai](../../Architecture/03_Runtime/knowledge_update_pipeline.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

# 05 · Yêu cầu và nghiệm thu chức năng

Các mã dưới đây nhóm hành vi để tra cứu. Cột cuối chỉ đến nơi xác minh khi thay đổi sản phẩm.

| Nhóm | Hành vi phải giữ | Bằng chứng trong repo |
| --- | --- | --- |
| Nguồn | Cấu hình nguồn độc lập, báo kết quả từng nguồn và giới hạn đầu vào xử lý | [Fetcher tests](../../tests/fetchers), [pipeline tests](../../tests/pipelines) |
| Bản ghi | Giữ nguồn, hash, thời gian và phiên bản xử lý. Chỉ trả bản ghi còn hiệu lực | [Storage](../../tests/storage), [mô hình](07_Data_Model.md) |
| Tìm kiếm | Áp giới hạn ID trước khi xếp hạng. Từ chối vector và hybrid với Guest | [Routes](../../app/api/v1/routes.py), [API tests](../../tests/api) |
| QA | Cho phép ghim bài được đọc. Chặn nguồn lạ, trả trạng thái thiếu bằng chứng hoặc lỗi rõ ràng | [QA](../../tests/services/qa), [prompt tests](../../tests/prompts) |
| Tài khoản | Khách đọc trước. Dữ liệu cá nhân gắn với phiên hiện tại. Thu hồi quyền có hiệu lực tại backend | [Identity](../../app/services/identity), [accounts](../Accounts.md) |
| Digest | Chọn ngày UTC đã kết thúc để gửi. Bảo toàn bản lưu và đối soát giao nhận trước khi thử lại | [Generator](../../app/services/digest/generator.py), [publication](../../app/services/notification/digest.py) |
| Kênh ngoài | Xác thực callback riêng, kiểm tra đồng ý nhận và quyền nguồn MCP | [Tích hợp](../../tests/integrations), [MCP](../../tests/mcp) |
| Vận hành | Phát hiện lỗi phụ thuộc, bảo vệ backup, vô hiệu hóa phiên phục hồi và xác minh lại | [Deployment tests](../../tests/deployment), [smoke v1](../../tests/e2e/test_v1_smoke.py) |

## Kịch bản nghiệm thu quyền

Chuẩn bị một bài công khai, một bài nội bộ, hai User và một Admin trên staging. Dùng cookie jar riêng cho từng người. So sánh kết quả Guest và User với cùng truy vấn. Xác minh Admin đọc được cả hai bài, User A giữ đánh giá riêng, User B chưa đánh giá. Thu hồi phiên và xác nhận thao tác tiếp theo bị từ chối. Lặp lại sau khi phục hồi.

[Hướng dẫn diễn tập](../Operations/Runbook.md#candidate-verification) · [Yêu cầu phi chức năng](10_Non_Functional_Requirements.md)

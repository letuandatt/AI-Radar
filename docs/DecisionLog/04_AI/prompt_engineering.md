# Prompt có phiên bản, kiểm tra đầu ra

**Thay thế · 1.0.0**

## Bối cảnh

Mẫu trích xuất, tổng hợp và QA thay đổi riêng. ID dài làm tăng nguy cơ tham chiếu sai khi sinh câu trả lời có cấu trúc.

## Quyết định hiện hành

Lưu mẫu Markdown ở [prompts](../../../prompts), nạp qua app/prompts. Dùng bí danh E, P, B cho từng yêu cầu phù hợp. QA có nhãn K riêng. Backend đối chiếu và giải mã trước khi lưu.

## Đánh đổi

Lỗi mã lạ phải bị phát hiện. Khi sửa prompt, xem diff cả mẫu chuẩn và test ràng buộc. Việc cập nhật golden tự nó không chứng minh kết quả tốt hơn.

[Đối chiếu triển khai](../../../app/prompts/id_mapper.py) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

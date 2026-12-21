# Một điểm vector cho một bài

**Điều chỉnh · 1.0.0**

## Bối cảnh

Mỗi bài có một ID để đối chiếu nguồn. Cách nhúng chỉ dựa vào tiêu đề và tóm tắt trước đây không phản ánh chuỗi đầu vào hiện tại.

## Quyết định hiện hành

[ContextBuilder](../../../app/services/embedding/context_builder.py) dựng phần đầu gồm nguồn, loại, ngày và chủ đề rồi nối content_text. Đơn vị đồng bộ là bài. Giới hạn ký tự ngữ cảnh QA áp dụng sau truy xuất.

## Đánh đổi

Đơn giản hóa đồng bộ và trích dẫn. Một vector có thể làm mờ chi tiết bài dài. Đánh giá bằng chứng truy xuất trước khi cân nhắc chia đoạn.

[Đối chiếu triển khai](../../../app/services/vector/sync_service.py) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

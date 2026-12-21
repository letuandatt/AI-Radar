# Dùng LangChain tại các adapter phù hợp

**Điều chỉnh · 1.0.0**

## Bối cảnh

Các model có kiểu request, phản hồi có cấu trúc và cách báo lỗi khác nhau.

## Quyết định hiện hành

Adapter sử dụng ChatGroq và ChatOllama. Backend sở hữu provider chain, phân tích truy vấn, RAG, vòng đời quota và kiểm tra trích dẫn.

## Đánh đổi

Giữ chính sách chung khi đổi model. Cần test từng adapter và lỗi schema. Không suy ra mọi thao tác tìm kiếm hoặc lưu vector đều chạy qua LangChain.

[Đối chiếu triển khai](../../../app/integrations/llm/factory.py) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

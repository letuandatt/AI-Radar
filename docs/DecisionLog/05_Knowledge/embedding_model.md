# Khớp model truy vấn với collection

**Thay thế · 1.0.0**

## Bối cảnh

Đề xuất ban đầu chỉ dùng Cohere. Cần hỗ trợ triển khai giữ truy vấn tại máy riêng.

## Quyết định hiện hành

Mặc định Ollama với nomic-embed-text-v2-moe 768 chiều. Có thể chọn Cohere embed-multilingual-v3.0 1.024 chiều. MCP cần cho phép rõ ràng nếu gửi truy vấn ra ngoài.

## Đánh đổi

Không trộn hai không gian vector. Khi đổi model, dựng kho riêng, so sánh truy vấn, số điểm và quyền rồi mới chuyển. Cùng số chiều vẫn có thể khác ngữ nghĩa.

[Đối chiếu triển khai](../../../app/services/embedding/factory.py) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

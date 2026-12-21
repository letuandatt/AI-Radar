# Lần theo tính năng trong code

| Tình huống | Điểm vào | Chỗ xử lý cần đọc |
| --- | --- | --- |
| Web không qua bước kiểm tra phiên | [SessionGate](../../../web/src/pages/auth/SessionGate.tsx) | [Auth routes](../../../app/api/v1/auth.py), [web config](../../../app/api/config.py) |
| Đổi nguồn, lọc bài | [KnowledgePage](../../../web/src/pages/KnowledgePage.tsx) | [Routes](../../../app/api/v1/routes.py), [browse store](../../../app/storage/knowledge/browse_store.py) |
| Thêm URL | [AddKnowledgeModal](../../../web/src/components/knowledge/AddKnowledgeModal.tsx) | [ManualAddService](../../../app/services/knowledge/manual_add_service.py) |
| Phản hồi cá nhân | [FeedbackButtons](../../../web/src/components/knowledge/FeedbackButtons.tsx) | [Feedback API](../../../app/api/v1/feedback.py), [personal](../../../app/services/feedback/personal.py) |
| Hỏi đáp | [useChat](../../../web/src/hooks/useChat.ts) | [Chat route](../../../app/api/v1/chat.py), [RAG](../../../app/services/qa/rag_executor.py) |
| Đọc bản tin | [DigestPage](../../../web/src/pages/DigestPage.tsx) | [Reviews](../../../app/services/identity/reviews.py), [digest records](../../../app/storage/knowledge/digest_records.py) |
| Hồ sơ và tùy chọn | [Views](../../../web/src/pages/auth/Views.tsx) | [Me](../../../app/api/v1/me.py), [consent](../../../app/services/identity/consent.py) |
| Theo dõi mô hình | [Monitoring](../../../web/src/pages/admin/Monitoring.tsx) | [LLM route](../../../app/api/v1/llm.py), [activity](../../../app/api/v1/admin.py) |
| Kênh gửi | [Integrations](../../../web/src/pages/admin/Integrations.tsx) | [Admin](../../../app/api/v1/admin.py), [notifications](../../../app/api/v1/notifications.py) |
| Quản trị người dùng | [Accounts](../../../web/src/pages/admin/Accounts.tsx) | [Admin accounts](../../../app/api/v1/admin_accounts.py) |
| Theo dõi hạ tầng | [Ops API](../../../app/api/v1/ops.py) | [Health](../../../app/services/ops/health.py), [metrics](../../../app/core/metrics.py) |

[Danh sách HTTP](../../API.md#danh-mục-http) · [CLI và cấu hình](../../FolderStructure.md)

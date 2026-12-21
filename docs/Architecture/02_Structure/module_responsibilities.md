# Trách nhiệm module

| Quyết định | Nơi sở hữu | Không nên đặt ở |
| --- | --- | --- |
| Khi chạy acquisition | [Scheduler](../../../app/core/scheduler.py) và [application](../../../app/core/application.py) | Request mở trang chủ |
| Điều kiện chọn bài | [BrowseService](../../../app/services/repository/browse_service.py) và [ReadScope](../../../app/models/read_scope.py) | Chỉ lọc kết quả bằng JavaScript |
| Chọn LLM và giới hạn | [Factory](../../../app/integrations/llm/factory.py) và [provider chain](../../../app/integrations/llm/provider_chain.py) | Code component hoặc prompt |
| Cho phép thao tác | [Policy](../../../app/services/identity/policy.py) và [dependencies](../../../app/api/dependencies.py) | Cờ quyền do client tự gửi |
| Phê duyệt digest | [Reviews](../../../app/services/identity/reviews.py) | Trang hiển thị bản tin |
| Chọn nhận email | [Consent](../../../app/services/identity/consent.py) | Kết quả đăng ký tài khoản |
| Phân biệt giao nhận và lỗi | [Notification service](../../../app/services/notification/service.py) và [store](../../../app/storage/knowledge/notification_store.py) | Suy từ mã HTTP của lần mở trang |
| Kiểm tra máy đích | [Production check](../../../scripts/production_check.py) | Health công khai |

## Khi nào sửa bootstrap?

Thêm một implementation cần khởi tạo tài nguyên thì kiểm tra [repository bootstrap](../../../app/services/repository/bootstrap.py). Để đưa nó ra web, kiểm tra [WebServices](../../../app/api/factory.py) và [start_web](../../../app/api/bootstrap.py). Xác định cách trả lỗi khi dịch vụ không được cấu hình và cách dừng tài nguyên khi shutdown.

# 09 · Tích hợp bên ngoài

## Dữ liệu qua ranh giới hệ thống

| Kết nối | Khi nào phát sinh | Dữ liệu và điều kiện |
| --- | --- | --- |
| [RSS, GitHub, Hugging Face](../../app/fetchers) | Chạy acquisition hoặc CLI lấy dữ liệu trực tiếp | URL, tham số nguồn, token nếu cấu hình. Giới hạn đầu vào xử lý không giảm số nguồn đã gọi |
| [PublicPageFetcher](../../app/services/knowledge/url_fetcher.py) | Manual Add | URL do người vận hành cung cấp, kiểm tra địa chỉ và nội dung trước xử lý |
| [Ollama](../../app/integrations/ollama) | Mặc định sinh văn bản | Prompt và dữ liệu cho tác vụ. Địa chỉ local của container khác host |
| [Groq](../../app/integrations/groq) | Khi cấu hình primary, fallback hoặc Manual Add | Nội dung đưa vào mô hình rời máy. Kiểm tra khóa, model, phạm vi dữ liệu và ngân sách trước khi bật |
| [Embedding](../../app/services/embedding/factory.py) | Lập chỉ mục, vector và hybrid | Ollama dùng `nomic-embed-text-v2-moe` 768 chiều. Cohere dùng `embed-multilingual-v3.0` 1.024 chiều và khóa riêng |
| [Qdrant](../../app/storage/vector/qdrant_store.py) | Đọc và ghi vector, kiểm tra phụ thuộc | Collection riêng, không công khai port lưu trữ. HTTPS dùng API key và CA |
| [Brevo](../../app/integrations/email) | Thư tài khoản hoặc email digest theo cấu hình | Địa chỉ và nội dung gửi. Xác minh sender, tracking, suppression, webhook và đồng ý nhận theo mục đích |
| [Zalo OA](../../app/integrations/zalo) | Webhook chủ tài khoản hoặc kênh chủ động | Chữ ký, cửa sổ thời gian, đúng OA, chính sách người nhận. Chưa có nguồn cấp phép gửi chủ động thật |

Chỉ chấp nhận hai lựa chọn sinh văn bản `ollama` và `groq`. [Cấu hình](../../app/config/settings.py) cho tối đa một fallback khác primary. Chọn fallback từ xa có thể chuyển nội dung ra ngoài khi primary lỗi. Việc chọn embedding độc lập với lựa chọn sinh văn bản.

## Giao diện có giới hạn

- [MCP](../API.md#mcp-chỉ-đọc) phục vụ ba công cụ chỉ đọc. Mặc định tắt và không công khai nguồn nào. Tên nguồn MCP khác cơ chế cặp loại và tên của web. Chọn tập đã duyệt riêng. Cho phép nhúng từ xa là quyết định độc lập.
- [ExternalAPIService](../../app/services/external_api/service.py) chỉ phục vụ job nội bộ. [Danh mục thao tác](../../app/integrations/external/operations.py) hiện trống. Không có đường dẫn web chuyển tiếp URL tùy ý.
- [Webhook](../API.md#webhooks) dùng chính sách riêng, tách khỏi phiên web. Kết quả nhận webhook và kết quả gửi phản hồi cần đối soát riêng.

## Trước khi mở kênh

Kiểm tra dữ liệu nào rời máy, nơi giữ bí mật, quyền gọi lại, giới hạn phí, phản ứng với timeout và cách đối soát yêu cầu không rõ kết quả. Môi trường triển khai đang bắt buộc đóng đăng ký, mail, callback, digest, Zalo và MCP. Xem [runbook](../Operations/Runbook.md).

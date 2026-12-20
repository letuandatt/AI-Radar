# Tài liệu API AI-Radar

## 1. Giới thiệu
AI-Radar là một hệ thống Knowledge Intelligence được thiết kế để tự động thu thập, xử lý và truy xuất tri thức liên quan đến AI. Tài liệu này mô tả các interface mà AI-Radar cung cấp để tương tác với hệ thống, bao gồm Web API, Internal API và Webhook.

**Phạm vi**

- **Web API** phục vụ giao diện đọc tin và hỏi đáp trên cùng origin tại `/api/v1`.
- **Internal/Admin API:** Được sử dụng bởi bộ lập lịch (ví dụ: GitHub Actions) hoặc quản trị viên để kích hoạt các quy trình nền.
- **External Webhook:** Được sử dụng bởi Zalo Official Account (OA) để nhận tin nhắn từ người dùng và gửi thông báo.

**Mối quan hệ với các tài liệu khác:**
- SDD mô tả yêu cầu và chức năng của hệ thống.
- Architecture mô tả cấu trúc và cách tổ chức hệ thống.
- Decision Log giải thích các quyết định thiết kế.
- API mô tả các interface được cung cấp bởi AI-Radar để tương tác với hệ thống.

Web UI gọi trực tiếp API của AI-Radar. Các endpoint này dành cho người dùng của bản triển khai và chưa có cam kết API công khai cho bên thứ ba.

## 2. Base URL & Môi trường
Base URL phụ thuộc vào môi trường triển khai.

Ví dụ:

- Local Development
- Production

Giá trị cụ thể được xác định bởi cấu hình triển khai.

Tất cả các endpoint đều tương đối so với Base URL này.

## 3. Xác thực & Bảo mật

### Web API

Trình duyệt gửi thông tin xác thực cùng origin. Khi cấu hình `WEB_USERNAME` và `WEB_PASSWORD`, máy chủ yêu cầu HTTP Basic. Khi mở dịch vụ ra ngoài loopback, cần bật xác thực và HTTPS. Máy chủ kiểm tra host, origin và giới hạn thân yêu cầu ở 65.536 byte. Khóa của nhà cung cấp LLM chỉ nằm ở backend.

### Xác thực Internal API
- **Header:** `X-API-Key`
- **Giá trị:** API Key được cấu hình trong môi trường triển khai.
- **Cách dùng:** Áp dụng cho endpoint quản trị có yêu cầu API Key. Web Chat không yêu cầu header này.

### Bảo mật Webhook

Zalo OA gửi đúng một header `X-ZEvent-Signature` dạng `mac=<hex>`. Máy chủ tính SHA-256 từ app ID đã cấu hình, body gốc, timestamp gốc và OA secret key theo thứ tự này rồi so sánh trong thời gian hằng.

## 4. Quy ước chung
- **HTTP Methods:** Chủ yếu là `POST` để kích hoạt hành động và nhận webhooks. `GET` cho kiểm tra sức khỏe hệ thống.
- **Content-Type:** `application/json` cho thân yêu cầu và phản hồi JSON. Web Chat hỗ trợ thêm `text/event-stream` cho phản hồi.
- **Encoding:** UTF-8.
- **Quy ước đặt tên:** Tất cả các trường JSON sử dụng `snake_case`.

## 5. Định dạng Phản hồi Chuẩn

Web Chat trả trực tiếp dữ liệu ở mục 7.3, không bọc trong trường `data`.

### Phản hồi Thành công
```json
{
  "status": "success",
  "data": {
    // Payload cụ thể cho từng endpoint
  },
  "timestamp": "<ISO8601 Timestamp>"
}
```

### Phản hồi Lỗi
```json
{
  "status": "error",
  "code": "ERROR_CODE",
  "message": "Mô tả lỗi dễ hiểu cho con người",
  "timestamp": "<ISO8601 Timestamp>"
}
```

## 6. Xử lý Lỗi
Hệ thống sử dụng các mã trạng thái HTTP chuẩn kết hợp với mã lỗi tùy chỉnh trong phần thân phản hồi.

| HTTP Status | Custom Code | Mô tả | Hành động khuyến nghị |
| :--- | :--- | :--- | :--- |
| 400 | `INVALID_PAYLOAD` | Phần thân yêu cầu bị sai định dạng hoặc thiếu trường bắt buộc. | Kiểm tra lại định dạng yêu cầu. |
| 401 | `UNAUTHORIZED` | Thiếu hoặc sai `X-API-Key` / Chữ ký Webhook. | Xác minh lại thông tin xác thực. |
| 403 | `FORBIDDEN` | Truy cập bị từ chối cho vai trò/ngữ cảnh hiện tại. | Liên hệ quản trị viên. |
| 500 | `INTERNAL_ERROR` | Lỗi máy chủ không mong đợi. | Thử lại sau; kiểm tra log nếu lỗi kéo dài. |
| 503 | `SERVICE_UNAVAILABLE` | Dịch vụ cốt lõi (Qdrant/Groq) ngừng hoạt động. | Chờ dịch vụ phục hồi. |

## 7. API Endpoints

### 7.1 Health Check
Kiểm tra trạng thái hoạt động của ứng dụng và các phụ thuộc cốt lõi.

- **Endpoint:** `GET /health`
- **Xác thực:** Không (Công khai)
- **Phản hồi (200 OK):**
```json
{
  "status": "healthy",
  "services": {
    "qdrant": "connected",
    "groq": "available"
  }
}
```

### 7.2 Trigger Knowledge Update
Kích hoạt thủ công **Knowledge Update Pipeline**. Thường được gọi bởi GitHub Actions Cron hoặc script admin.

- **Endpoint:** `POST /api/v1/update`
- **Xác thực:** Bắt buộc (`X-API-Key`)
- **Request Body:** (Tùy chọn)
```json
{
  "force_refresh": false
}
```

- **Phản hồi (200 OK):**
```json
{
  "status": "success",
  "data": {
    "job_id": "uuid-1234-5678",
    "message": "Knowledge Update Pipeline đã bắt đầu."
  }
}
```

- **Ghi chú:**
  - Pipeline chạy bất đồng bộ. Endpoint này chỉ xác nhận job đã được xếp hàng/bắt đầu.
  - Nếu `force_refresh` là true, hệ thống có thể bỏ qua kiểm tra trùng lặp cho lần chạy hiện tại.

### 7.3 Hỏi đáp theo nguồn với `POST /api/v1/chat/query`

Đường dẫn rút gọn `/api/chat/query` trong đặc tả giao diện tương ứng với `/api/v1/chat/query` trong ứng dụng. Gửi `Content-Type: application/json`. Mặc định máy chủ trả JSON. Để nhận SSE, dùng `fetch` với phương thức POST và `Accept: text/event-stream`.

```json
{
  "query": "Bài này nói gì về RAG?",
  "conversation_id": "reading-42",
  "context_knowledge_id": "demo-rag"
}
```

| Trường | Quy tắc |
| --- | --- |
| `query` | Bắt buộc, từ 1 đến 1.000 ký tự sau khi cắt khoảng trắng ở hai đầu. |
| `conversation_id` | Có thể bỏ qua hoặc gửi `null` để máy chủ tạo mã. Nếu truyền, dùng 1–64 ký tự thuộc `[A-Za-z0-9_-]`. Mã này dùng để đối chiếu lượt hỏi. Máy chủ không lưu lịch sử hội thoại. |
| `context_knowledge_id` | Mã bài còn tồn tại, tối đa 64 ký tự. Bài được ghim ở vị trí K1. Bỏ qua hoặc gửi `null` để tìm trong kho mà không ghim bài. |

Ví dụ phản hồi JSON khi có bằng chứng

```json
{
  "conversation_id": "reading-42",
  "answer": "RAG truy xuất đoạn văn liên quan trước khi tạo câu trả lời [K1].",
  "citations": [
    {
      "knowledge_id": "demo-rag",
      "label": "K1",
      "title": "Retrieval-augmented generation",
      "url": "https://arxiv.org/abs/2005.11401",
      "relevance_score": 0.92
    }
  ],
  "grounded": true,
  "confidence": 0.91
}
```

`answer` là Markdown đã loại HTML thô. Mỗi trích dẫn có URL HTTP(S) tuyệt đối và mã bài để mở trong Web UI. `relevance_score` là độ liên quan của bài khi trích xuất metadata. `confidence` là độ tin cậy của câu trả lời. Cả hai nằm trong khoảng 0–1.

**HTTP 200 với `grounded: false` là kết quả hợp lệ** khi thiếu bằng chứng. Danh sách trích dẫn rỗng và `answer` có thể rỗng. Nếu kho không có bài nào, hệ thống bỏ qua cả bước phân tích câu hỏi và sinh câu trả lời bằng LLM.

#### Dòng sự kiện SSE

Mỗi sự kiện gồm dòng `event:`, dòng `data:` chứa JSON UTF-8 và một dòng trống. Backend kiểm tra toàn bộ câu trả lời trước khi chia nhỏ để gửi. Client đọc đến `done` hoặc `error`.

| Sự kiện | Dữ liệu và cách xử lý |
| --- | --- |
| `meta` | Nhận `conversation_id` và `phase: "retrieving"` ngay khi bắt đầu. |
| `token` | Nối nguyên văn `text`, giữ khoảng trắng và xuống dòng. Có thể không có sự kiện này. |
| `done` | Thay nội dung tạm bằng phản hồi hoàn chỉnh có cùng cấu trúc với JSON ở trên. |
| `error` | Kết thúc với `code` là `not_found`, `invalid_request` hoặc `unavailable` và thông báo an toàn trong `message`. |

#### Lỗi trước khi mở luồng

Máy chủ trả JSON có trường `detail`. Sau khi gửi `meta`, lỗi xử lý được báo bằng sự kiện `error`. Ví dụ, nếu bài ghim bị xoá giữa lượt hỏi, client bỏ ghim khi nhận `not_found`.

| HTTP | Nguyên nhân |
| --- | --- |
| 400 | Mã hội thoại sai định dạng hoặc câu hỏi vi phạm giới hạn cấu hình QA. |
| 401 / 403 | Thiếu xác thực hợp lệ hoặc origin bị từ chối. |
| 404 | Không tìm thấy bài đã ghim hoặc bài đã bị xoá. |
| 413 / 415 | Thân yêu cầu quá lớn hoặc kiểu nội dung khác `application/json`. |
| 422 | JSON sai cấu trúc, trường thừa, câu hỏi rỗng hoặc trường vượt giới hạn. |
| 503 | Chat, truy xuất hoặc LLM tạm thời không khả dụng, hoặc câu trả lời không qua kiểm tra. |

Phản hồi dùng `Cache-Control: no-store`. API không trả prompt, nội dung ngữ cảnh nội bộ hay chi tiết ngoại lệ.

### 7.4 Admin dashboard

Mở **Your space → Open dashboard** hoặc vào `/admin`. Trang dùng chung cơ chế
xác thực của web. Khi chạy cục bộ không đăng nhập, dashboard chỉ cho xem.
Khi đặt cả `WEB_USERNAME` và `WEB_PASSWORD` (ít nhất 16 ký tự) trong `.env.web`,
mọi người có thông tin đăng nhập này đều có quyền điều khiển kênh.
Chỉ chia sẻ tài khoản với người vận hành.

| API | Chức năng |
| --- | --- |
| `GET /api/v1/admin/activity?days=7` | Tổng hợp token, chi phí USD, số lần gọi và số lỗi từ nhật ký SQLite. Nhận 1–30 ngày, mặc định 7. Với 1 ngày, chia theo giờ. Các khoảng khác chia theo ngày. Thời điểm bắt đầu mỗi khoảng dùng UTC. |
| `GET /api/v1/admin/integrations` | Trả về giới hạn, cấu hình web khi khởi động, kênh được phép, kênh tạm dừng và quyền sửa. Không trả khóa bí mật hay kiểm tra kết nối trực tiếp với nhà cung cấp. |
| `PUT /api/v1/admin/integrations/{channel}` | Gửi JSON `{"paused":true}` để tạm dừng hoặc `{"paused":false}` để tiếp tục. Cần đăng nhập, `Origin` hợp lệ và `Content-Type: application/json`. Kênh `email`, `zalo` hoặc `log` nằm ngoài `NOTIFICATION_ENABLED_CHANNELS` sẽ trả 409. |

AI Monitoring hiển thị riêng ngân sách hôm nay của tiến trình web và lịch sử
AI trong khoảng đã chọn. Notification Center lọc theo ngày tạo (UTC), kênh,
loại và trạng thái. Trạng thái `accepted` chỉ xác nhận nhà cung cấp đã nhận yêu cầu.

Trạng thái tạm dừng được lưu trong SQLite. Web và tiến trình gửi cần dùng chung
`SQLITE_PATH`. Thay đổi có hiệu lực khi tác vụ thông báo tiếp theo khởi tạo dịch vụ,
không hủy lượt gửi đang chạy và không thay đổi phản hồi webhook.

## 8. Webhooks

### 8.1 Hỏi đáp qua Zalo OA

`POST /api/webhook/zalo` nhận JSON UTF-8 tối đa 65.536 byte. Route ẩn khỏi OpenAPI. Chỉ POST đúng đường dẫn này được miễn Basic Auth và kiểm tra Origin của web. Máy chủ vẫn kiểm tra Host, chữ ký, thời gian, app, OA và chủ tài khoản. Giữ nguyên từng byte của JSON qua reverse proxy. Tắt ghi body, header xác thực và thông tin người nhận ở proxy lẫn APM.

| HTTP | Ý nghĩa |
| --- | --- |
| 200 | Đã nhận vào hàng chờ, trùng sự kiện đã ghi hoặc bỏ qua loại sự kiện khác |
| 400 / 413 / 415 | JSON hoặc trường dữ liệu sai, quá lớn, sai loại nội dung |
| 401 / 403 | Chữ ký thiếu, sai hoặc hết hạn, sai đích hoặc người gửi, hoặc chính sách dữ liệu từ chối |
| 429 / 503 | Hết hạn mức, chưa bật, thiếu phụ thuộc, DB bận hoặc hết chỗ |

Handler trả hai cờ boolean `ok` và `duplicate`. Lỗi từ middleware có thể dùng định dạng lỗi chung. Phản hồi HTTP 200 chỉ xác nhận tiếp nhận. Worker có thể trả lời sau đó hoặc ghi nhận gián đoạn. Tin nhắn thiếu bằng chứng nhận được thông báo ngắn. Nếu QA lỗi, worker chỉ thử gửi một lời xin lỗi trước lần gửi đầu tiên.

### 8.2 Cấu hình và cấp quyền

Cả hai luồng mặc định tắt. Dùng Settings từ môi trường hoặc `.env` riêng trên máy chạy dịch vụ. Không commit bí mật, bản sao cơ sở dữ liệu hay mẫu tin nhắn thật.

- Cấu hình chung gồm `ZALO_APP_ID`, `ZALO_OA_ID`, `ZALO_ACCESS_TOKEN` và `ZALO_ID_HASH_KEY`. Giữ ID dạng chuỗi kể cả số 0 ở đầu. Tạo khóa HMAC riêng ngẫu nhiên và ổn định. Khi đổi khóa cần đối soát và chuyển đổi định danh cũ để tránh gửi trùng.
- Hỏi đáp cần `WEB_ENABLED=true` trong `.env.web`, HTTPS, Host hợp lệ, dịch vụ chat, `ZALO_OWNER_ID` và `ZALO_WEBHOOK_SECRET` chứa **OA secret key**. Không dùng `ZALO_APP_SECRET` hoặc access token thay thế. Chỉ bật `ZALO_WEBHOOK_ENABLED=true` sau khi hoàn tất kiểm tra bên dưới. Đặt lại false và khởi động lại để tắt.
- Mặc định `ZALO_ALLOW_REMOTE_QA=false` yêu cầu Ollama cục bộ cho cả LLM và embedding, kể cả cấu hình dự phòng. Chỉ chuyển sang true khi đã duyệt việc chuyển dữ liệu tới mọi dịch vụ liên quan. Dùng chung giới hạn QA và ngân sách LLM của ứng dụng.
- Luồng chủ động dùng `ZALO_RECIPIENT_ID` riêng. Bỏ `zalo` khỏi `NOTIFICATION_ENABLED_CHANNELS` để tắt. Thêm tên kênh không cấp quyền gửi. Cần nguồn bằng chứng nội bộ xác nhận từng tin, UID, OA, mục đích, tương tác còn hiệu lực, người nhận không chặn và không phát sinh phí. Bản này chưa nối nguồn cấp quyền thật. Khi thiếu bằng chứng, kết quả là `policy_not_verified`. Không dùng webhook hay trạng thái theo dõi làm căn cứ phát bản tin.
- Trước khi bật thật, đối chiếu khóa và mẫu chữ ký OA độc lập, quyền ứng dụng, phiên bản API, giới hạn ký tự, thời hạn ACK và lịch phát lại, chính sách dữ liệu, quota và phí từng loại tin. Giữ luồng liên quan tắt nếu chưa xác minh. Kiểm thử tự động chỉ dùng dữ liệu và transport giả cho OA.

### 8.3 Vận hành và đối soát

Dùng một tiến trình sở hữu worker cho mỗi SQLite bền vững trên đĩa cục bộ. Worker giữ câu hỏi trong RAM. Cấu hình mặc định gồm `ZALO_REPLAY_SECONDS=300`, `ZALO_QUEUE_SIZE=8`, `ZALO_WORKER_COUNT=1`, `ZALO_USER_PER_MINUTE=5`, `ZALO_GLOBAL_PER_MINUTE=10`. Theo dõi tần suất 429/503, chi phí LLM, hạn mức OA và các lượt bị gián đoạn. Không tăng cửa sổ thời gian để xử lý lỗi chữ ký.

- Đối chiếu `zalo_events.delivery_id` với `GET /api/v1/notifications?channel=zalo` và `GET /api/v1/notifications/{delivery_id}`. Xem riêng `qa_status` và trạng thái giao tin. `accepted` nghĩa là OA đã nhận lệnh.
- Khi gặp `interrupted`, `sending` tồn đọng hoặc `unknown`, đối chiếu với OA trước mọi quyết định gửi lại. Không xóa khóa để thử lại. Sau khi tiến trình dừng, câu hỏi chưa xử lý không thể khôi phục. Khi khởi động, worker đánh dấu việc dang dở và dọn sự kiện đã hoàn tất với kết quả accepted sau 30 ngày, giữ khóa giao tin. Xác minh khoảng này dài hơn lịch gửi lặp thực tế.
- Nếu OA từ chối quyền hoặc token, client dừng gửi và ghi cảnh báo đã lọc. Tắt luồng, thay token thủ công trong kho bí mật, khởi động lại và xác minh quyền đúng OA. Chỉ mở lại cho lượt hợp lệ tiếp theo. Probe riêng dùng GET `/v2.0/oa/getoa` với quyền quản lý thông tin OA, tối đa 3 giây. Gửi tin Tư vấn dùng POST `/v3.0/oa/message/cs`, giới hạn nội bộ 1.900 ký tự sau định dạng.

Tham khảo [sự kiện nhận tin](https://developers.zalo.me/docs/official-account/webhook/tin-nhan/su-kien-nguoi-dung-gui-tin-nhan), [tin Tư vấn](https://developers.zalo.me/docs/official-account/tin-nhan/tin-tu-van/gui-tin-tu-van-dang-van-ban), [thông tin OA](https://developers.zalo.me/docs/official-account/quan-ly/quan-ly-thong-tin-oa/lay-thong-tin-zalo-official-account) và [mã lỗi OA](https://developers.zalo.me/docs/official-account/phu-luc/ma-loi).

## 9. Tham chiếu Mô hình Dữ liệu

### HealthStatus
| Trường | Kiểu | Mô tả |
| :--- | :--- | :--- |
| `status` | String | Trạng thái tổng thể của hệ thống ("healthy", "degraded"). |
| `services` | Object | Trạng thái của các phụ thuộc riêng lẻ. |

### UpdateTriggerRequest
| Trường | Kiểu | Bắt buộc | Mô tả |
| :--- | :--- | :--- | :--- |
| `force_refresh` | Boolean | Không | Nếu true, bỏ qua một số kiểm tra cache/trùng lặp. |

### ZaloWebhookPayload

| Trường | Kiểu | Ý nghĩa |
| --- | --- | --- |
| `app_id`, `recipient.id` | String | Ứng dụng và OA nhận sự kiện |
| `event_name` | String | Chỉ xử lý `user_send_text` |
| `sender.id` | String | UID chủ dự án đã cấu hình |
| `message.msg_id` | String | Khóa tin nhắn để chống xử lý trùng |
| `message.text` | String | Câu hỏi theo giới hạn QA |
| `timestamp` | String | Thời gian Unix theo mili giây |

## 10. Quản lý Phiên bản
- **Phiên bản hiện tại:** v1
- **Chiến lược:** URI Versioning (nếu áp dụng cho HTTP API). (ví dụ: `/api/v1/...`).
- **Chính sách:** Vì đây là dự án cá nhân, các thay đổi phá vỡ tương thích (breaking changes) có thể xảy ra mà không cần thông báo deprecation trước trong giai đoạn đầu. Tuy nhiên, giao diện Webhook cho Zalo sẽ được giữ ổn định để đảm bảo hoạt động liên tục.
## MCP chỉ đọc trong 0.7.0

Chạy `python -m scripts.mcp_server` từ thư mục dự án với Python 3.12 và
`requirements.txt`. Tiến trình độc lập, mặc định tắt. Khi bật, chỉ những bản ghi
còn hiệu lực thuộc nguồn có tên khớp chính xác trong `MCP_ALLOWED_SOURCE_NAMES`
mới được xuất. Tên nguồn là ranh giới cấp quyền cho toàn bộ bài trong nguồn đó.
Chỉ chọn nguồn công khai đã kiểm duyệt. Không đưa dữ liệu bí mật vào nội dung bài.
Tên nguồn rỗng cho kết quả rỗng. Văn bản trả về là dữ liệu không đáng tin cậy,
không thực thi chỉ dẫn trong đó.

```dotenv
MCP_ENABLED=true
MCP_TRANSPORT=stdio
MCP_ALLOWED_SOURCE_NAMES=["news"]
SQLITE_PATH=/data/knowledge.db
BM25_INDEX_PATH=/data/bm25_index.pkl
QDRANT_URL=http://127.0.0.1:6333
EMBEDDING_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
```

| Tool | Đầu vào | Phạm vi |
| --- | --- | --- |
| `list_recent_items` | `limit` mặc định 20, giới hạn 1–100 | Mới nhất trước, cùng ngày xếp theo ID. Chỉ tóm tắt |
| `get_knowledge_item` | `item_id` UUID | Chi tiết, nội dung tối đa 10.000 ký tự, metadata đã chọn và trích dẫn. Bài ngoài quyền hoặc đã xóa trả `found=false` |
| `search_knowledge` | `query` 1–1.000 ký tự, `top_k` mặc định 10, giới hạn 1–50 | Hybrid trên tập được phép. `source_types` chọn rss, github, huggingface. Bỏ qua, null hoặc [] giữ đủ ba loại |

Thời gian UTC hoặc null. URL không đủ an toàn, có query hoặc fragment trả null.
Mặc định 500 ký tự cho đoạn tóm tắt và 256 KiB cho kết quả JSON UTF-8, tính cả
phần text SDK xuất kèm. `truncated=true` báo cắt bớt. `total_matches` đếm kết quả đã trả.

Kho SQLite có sẵn với schema hợp lệ là bắt buộc. Ưu tiên bản chụp SQLite đã checkpoint
và các chỉ mục cùng thời điểm. Thiếu kho trả `repository_unavailable`. Tìm kiếm yêu cầu
BM25 do ứng dụng tạo từ nguồn tin cậy, Qdrant cục bộ và đúng model embedding đã lập chỉ mục.
Thiếu một nhánh trả `search_unavailable`, danh sách và chi tiết vẫn dùng được.
Chỉ dùng Ollama loopback hoặc Cohere đã cấu hình. Với Cohere, truy vấn sẽ ra ngoài
máy nên phải có `MCP_ALLOW_REMOTE_EMBEDDING=true` và khóa hợp lệ. Mặc định trả
`remote_embedding_blocked` trước khi gửi. Không gọi LLM sinh văn bản.

Stdio chỉ dành stdout cho giao thức. Để dùng `MCP_TRANSPORT=streamable-http`, đặt
`MCP_AUTH_TOKEN` bằng bí mật riêng và dùng `http://127.0.0.1:8765/mcp`.
Chỉ bind IP loopback, Host phải đúng địa chỉ và cổng. Nếu client gửi Origin, khai
báo chính xác trong `MCP_ALLOWED_ORIGINS`, ví dụ `["http://localhost:8080"]`.
Host hoặc Origin sai trả 403. Mỗi lượt phải có `Authorization: Bearer <token>`
hoặc nhận 401. Không đưa token vào URL. Khởi động lại khi xoay token.
Không chuyển tiếp cổng, không chia sẻ token với web. Không có SSE cũ hoặc OAuth.

## Gọi API ngoài từ job nội bộ trong 0.7.0

`ExternalAPIService` chỉ nhận mã thao tác đã duyệt. Không có route FastAPI nhận URL.
`EXTERNAL_API_ENABLED=false` và danh mục thao tác trống trong bản phát hành này.
Chỉ bật sau khi đã duyệt host HTTPS, IP công khai, đường dẫn, schema, quyền token
và khả năng chống gửi trùng tại đối tác. Không tự theo redirect.
Dùng `request_validated` để nhận dữ liệu đúng schema cùng mã yêu cầu, mã HTTP,
số lần thử và thời gian. `request_json` chỉ lấy dữ liệu. Khi POST có trạng thái
`unknown`, đối soát với đối tác trước khi gửi lại. Không suy ra thất bại từ timeout.

### Accounts (0.8.0)

The browser first reads `GET /api/v1/auth/session`. A 204 selects the legacy
reader and its existing Basic authentication policy. A 200 selects the account
reader. Check the viewer, CSRF proof and feature flags before rendering.
Failures must not open the legacy app. The server checks the HTTP method, route and live session.
Unknown operations and interactive documentation are blocked.
Signed webhooks and unsubscribe callbacks retain their separate authentication.

Follow the [installation and recovery runbook](Accounts.md) before enabling accounts.

| Path under /api/v1/auth | Request | Success |
| --- | --- | --- |
| GET /session | No parameters | 200 with viewer or null and CSRF proof, 204 in legacy |
| POST /login | email, password | 200 with rotated cookie and proof |
| POST /logout | Empty JSON object | 204 for this device |
| POST /logout-all | Empty JSON object | 204 for all sessions |
| POST /register | email | 202 with a generic message |
| POST /verify-email | token, display_name, password | 201, then sign in |
| POST /forgot-password | email | Generic 202 when recovery is enabled |
| POST /reset-password | token, new_password | 204, then sign in |
| POST /reauthenticate | current_password | 200 with fresh cookie and proof |

Every browser POST or PUT requires the exact Origin, application/json and X-CSRF-Token from
the current session response. Never log cookies or include proof in URLs.
The guest proof lasts ten minutes. Sessions expire after 30 minutes idle or
12 hours absolute. Session polling does not extend either deadline.
On 401 or 403 refresh the session without replaying the POST. Honor Retry-After
on 429. Reader GET requests also include the proof to detect stale tabs.

Registration is disabled by default. Account mail uses Brevo with tracking
disabled. Open the fragment link and submit the form to redeem a code once.
Registration links last 30 minutes and reset links last 15 minutes.
For a visual preview use `npm --prefix web run dev:mock` and open /login
directly with fictional inputs. The mock home page remains the demo reader.

#### Access under /api/v1

| Account state | Available operations |
| --- | --- |
| Guest | Health, readiness, UI schema, public feed, detail, filters, facets, keyword search, related stories and reviewed editions |
| User | Guest operations, semantic search, personal feedback, preferences and Ask AI |
| Admin | User operations, all live sources and saved editions, Manual Add, statistics, monitoring, deliveries, integration controls, account directory and audit |

Admins can only read their own personal feedback and quota. Browser roles do
not grant permissions to CLI, MCP, email, cron or Zalo.

WEB_PUBLIC_SOURCES defaults to an empty list. Each pair is exact and
case-sensitive. Allowed types are rss, github and huggingface. To publish a
single source, set the following values in .env.web and restart the process.

```dotenv
WEB_PUBLIC_SOURCES=[{"source_type":"rss","source_name":"Example"}]
WEB_CHAT_DAILY_LIMIT=20
```

GET /knowledge/facets returns live source pairs. Guests send method "keyword"
to POST /retrieval/search. Guest related results also require the local BM25
index. Search and related requests share 30 requests per minute per guest IP
or 60 per signed-in account. GET /me/quota returns used, limit and reset_at.
JSON and SSE both consume one question upon admission, including failures or
disconnections after admission. The counter resets at 00:00 UTC. A zero limit
disables admission. Existing provider budgets still apply.

#### Offline feedback cutover

Stop web and batch writers. Use an initialized repository copy, bootstrap
the owner once and confirm SQLITE_PATH. Inspect first even on an empty
repository. Replace OWNER_UUID with the printed bootstrap ID.

```bash
python -m scripts.manage_accounts migrate-feedback --owner-id OWNER_UUID --dry-run
python -m scripts.manage_accounts migrate-feedback --owner-id OWNER_UUID --backup /private/pre-accounts.db
```

Resolve missing articles or invalid rows first. Choose a new path in a
private directory outside the repository. The command checks a restored copy
before changing data. Keep the backup offline. It contains accounts and
sessions. Migration preserves votes for the owner, removes their effect on
shared scores and sets identity_state.activated_at. The identity schema
stays at version 1 with additive tables. Rerunning leaves votes intact.
Personal feedback requires this cutover. Legacy web startup is blocked
afterward. A restore loses subsequent changes. Stop writers, verify the
restored copy separately and invalidate restored sessions before restarting.

#### Local digest approval

```bash
python -m scripts.manage_accounts review-digest --date YYYY-MM-DD --admin-id ADMIN_UUID
```

Check the entire preview in a private terminal, including summaries, free
text, evidence and links. Type APPROVE only for a public edition. The CLI
rechecks the snapshot and active Admin before saving approval. Reads verify
evidence, source access and the fingerprint. Missing evidence, unsafe citation
links or incomplete aggregate provenance prevent publication. Historical
trend and pattern samples cannot establish full membership. Unapproved
editions stay internal. Review and archive reads never trigger generation
or delivery. Accounts remain loopback-only.

#### Account operations under /api/v1

| Method and path | Access and behavior |
| --- | --- |
| GET, PUT /me/profile | Own verified address and name. Only display_name is writable |
| PUT /me/password | current_password and new_password. Ends all sessions |
| GET, PUT /me/notifications | Own email_digest consent and effective status |
| GET /admin/accounts | Admin only. Masked address, role, status and cursor pagination |
| PUT /admin/accounts/{account_id}/role | Admin only. user or admin |
| PUT /admin/accounts/{account_id}/status | Admin only. active or disabled |
| POST /admin/accounts/{account_id}/revoke-sessions | Admin only. Empty JSON object |
| GET /admin/security-events | Admin only. Filter by UTC day, action, outcome and cursor |

Directory writes require a session authenticated within five minutes and revoke
the target's sessions and pending reset codes. Self-demotion and self-disable
return 409. Security history is pruned in batches after 90 days.

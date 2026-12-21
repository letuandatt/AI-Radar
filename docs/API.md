# API AI-Radar

Phiên bản ứng dụng **1.0.0** giữ tiền tố HTTP **`/api/v1`**. [OpenAPI trong repo](../web/openapi.json) mô tả kiểu dữ liệu. [Chính sách quyền](../app/services/identity/policy.py) và [kiểm tra phiên](../app/api/account_boundary.py) bổ sung các giới hạn khi chạy. Các callback và MCP có ranh giới xác thực riêng.

[Danh mục](#danh-mục-http) · [Phiên và tài khoản](#phiên-và-tài-khoản) · [Chat](#hỏi-đáp-theo-nguồn) · [Admin](#admin-dashboard) · [Webhooks](#webhooks) · [MCP](#mcp-chỉ-đọc)

## Kết nối từ trình duyệt

| Cách chạy | Origin dùng cho cả web và API |
| --- | --- |
| Native qua Vite | `http://127.0.0.1:5173` chuyển tiếp `/api/` tới port 8000, giữ Host |
| Docker local | `http://127.0.0.1:8080` theo mặc định |
| Staging riêng | Chính xác `WEB_PUBLIC_ORIGIN` qua proxy HTTPS |

Mỗi URL dưới đây tính từ origin của trình duyệt. Giữ cookie cùng origin, dùng UTF-8 và giới hạn thân yêu cầu 65.536 byte. Chế độ legacy có thể yêu cầu HTTP Basic. Trong accounts, API kiểm tra phiên và quyền từng route. Mở file OpenAPI trong repo để xem hợp đồng khi tài liệu tương tác bị chặn. Chỉ bật `WEB_DOCS_ENABLED` cho môi trường legacy phát triển nếu cần.

### Kiểm tra nhanh bằng PowerShell

```powershell
$base = 'http://127.0.0.1:5173'
Invoke-RestMethod "$base/api/v1/health"
Invoke-RestMethod "$base/api/v1/ready"
Invoke-RestMethod "$base/api/v1/knowledge?limit=5"
```

Các lệnh trên giả định không có Basic. Health trả `{"status":"ok"}`. Ready trả `ready` hoặc `degraded` với HTTP 200, `unavailable` với 503. Khi nghiệm thu chỉ chấp nhận `ready`. Nếu cần cập nhật dữ liệu, dùng [CLI và lịch thu thập](Architecture/03_Runtime/knowledge_update_pipeline.md). API web chỉ nhận một URL qua Manual Add.

## Danh mục HTTP

Mỗi dòng là một phương thức trong bản xuất OpenAPI. Cột quyền ghi vai trò tối thiểu ở chế độ accounts. User kế thừa Guest, Admin kế thừa User. **Phiên** chỉ các thao tác khởi tạo hoặc thay đổi phiên, vẫn chịu kiểm tra CSRF với POST và giới hạn riêng. Cột đầu vào liệt kê query hoặc tên model JSON. Tham số trong ngoặc nhọn được thay bằng giá trị thật trên đường dẫn.

| Phương thức và đường dẫn | Quyền | Query hoặc body | Kết quả thành công |
| --- | --- | --- | --- |
| `POST /api/v1/auth/forgot-password` | Phiên | Address | object |
| `POST /api/v1/auth/login` | Phiên | Login | SessionView |
| `POST /api/v1/auth/logout` | Phiên | Empty | 204 |
| `POST /api/v1/auth/register` | Phiên | Address | object |
| `POST /api/v1/auth/reset-password` | Phiên | Reset | 204 |
| `GET /api/v1/auth/session` | Phiên | — | SessionView / 204 |
| `POST /api/v1/auth/verify-email` | Phiên | Verify | object |
| `GET /api/v1/digest` | Guest | `date` | DigestView |
| `GET /api/v1/digest/history` | Guest | `limit` | string[] |
| `GET /api/v1/digest/latest` | Guest | — | DigestView |
| `GET /api/v1/health` | Guest | — | Status |
| `GET /api/v1/knowledge` | Guest | `source_types`, `source_names`, `topics`, `published_after`, `published_before`, `sort_field`, `sort_direction`, `limit`, `offset` | BrowsePage |
| `GET /api/v1/knowledge/facets` | Guest | — | SourceFacet[] |
| `POST /api/v1/knowledge/search` | Guest | BrowseQuery | BrowsePage |
| `GET /api/v1/knowledge/{item_id}` | Guest | — | BrowseDetail |
| `GET /api/v1/knowledge/{item_id}/related` | Guest | `top_k` | RetrievalResponse |
| `GET /api/v1/ready` | Guest | — | PublicReadiness |
| `POST /api/v1/retrieval/search` | Guest | SearchRequest | RetrievalResponse |
| `GET /api/v1/schema/{kind}` | Guest | — | UISchema |
| `POST /api/v1/auth/logout-all` | User | Empty | 204 |
| `POST /api/v1/auth/reauthenticate` | User | Confirmation | SessionView |
| `POST /api/v1/chat/query` | User | ChatQueryRequest | ChatResponse / SSE |
| `GET /api/v1/feedback/preferences` | User | — | UserPreferences |
| `GET /api/v1/knowledge/{item_id}/feedback` | User | — | UserFeedback |
| `PUT /api/v1/knowledge/{item_id}/feedback` | User | FeedbackRequest | UserFeedback |
| `GET /api/v1/me/notifications` | User | — | DeliveryState |
| `PUT /api/v1/me/notifications` | User | Preference | DeliveryState |
| `PUT /api/v1/me/password` | User | PasswordChange | 204 |
| `GET /api/v1/me/profile` | User | — | Profile |
| `PUT /api/v1/me/profile` | User | Rename | Profile |
| `GET /api/v1/me/quota` | User | — | Quota |
| `GET /api/v1/admin/accounts` | Admin | `role`, `status`, `cursor`, `limit` | Directory |
| `POST /api/v1/admin/accounts/{account_id}/revoke-sessions` | Admin | Empty | DirectoryEntry |
| `PUT /api/v1/admin/accounts/{account_id}/role` | Admin | RoleChange | DirectoryEntry |
| `PUT /api/v1/admin/accounts/{account_id}/status` | Admin | StatusChange | DirectoryEntry |
| `GET /api/v1/admin/activity` | Admin | `days` | ActivityBucket[] |
| `GET /api/v1/admin/integrations` | Admin | — | IntegrationState |
| `PUT /api/v1/admin/integrations/{channel}` | Admin | ChannelPause | IntegrationState |
| `GET /api/v1/admin/readiness` | Admin | — | ReadinessReport |
| `GET /api/v1/admin/security-events` | Admin | `day`, `action`, `outcome`, `cursor`, `limit` | History |
| `POST /api/v1/knowledge` | Admin | ManualAddRequest | ManualAddResult |
| `GET /api/v1/llm/status` | Admin | — | LLMStatus |
| `GET /api/v1/llm/usage` | Admin | `days` | LLMUsageSummary |
| `GET /api/v1/metrics` | Admin | — | MetricsView |
| `GET /api/v1/notifications` | Admin | `kind`, `channel`, `status`, `date`, `digest_date`, `limit` | NotificationDeliveryView[] |
| `GET /api/v1/notifications/{delivery_id}` | Admin | — | NotificationDeliveryView |
| `GET /api/v1/source-health` | Admin | — | SourceHealth[] |
| `GET /api/v1/statistics` | Admin | — | RepositoryStatistics |

### Đọc và tìm kiếm

- `GET /api/v1/knowledge` hỗ trợ phân trang. `POST /api/v1/knowledge/search` lọc theo `BrowseQuery`. Facets phản ánh các nguồn còn bài trong phạm vi đọc. Schema giao diện nhận `table`, `filter` hoặc `detail`.
- `POST /api/v1/retrieval/search` xếp hạng theo `keyword`, `vector` hoặc `hybrid`. Mặc định hybrid nên Guest phải chỉ rõ keyword. `top_k` mặc định 10, cho phép 1–50. `filters` chỉ nhận `source_types`, `source_names`, `topics`, `published_after` và `published_before`. Không truyền phân trang hoặc sắp xếp vào đây. `total_matches` đếm kết quả trả về.
- `GET /api/v1/digest?date=YYYY-MM-DD` dùng ngày UTC. History trả tối đa 366 ngày, mặc định 30, mới nhất trước. Guest và User chỉ thấy bản đã duyệt còn đủ bằng chứng. Latest có thể trả 404 dù Admin thấy một bản lưu.
- Feedback nhận `{"rating":"useful"}`, `{"rating":"not_useful"}` hoặc `{"rating":null}` để xóa lựa chọn. Gửi cùng giá trị không đảo trạng thái.
- Manual Add nhận `url` công khai và `title` tùy chọn. Kiểm tra riêng `status`, `indexing`, `analysis`, `importance` và `content_truncated`. Một bài có thể đã lưu nhưng chưa lập chỉ mục đầy đủ. Nguồn `manual` chỉ Admin thấy trong accounts. Thiếu cấu hình Groq trả 503.

Ví dụ tìm kiếm Guest trong console của trang accounts, sau khi trang đã mở

```javascript
const session = await fetch('/api/v1/auth/session', { cache: 'no-store' })
if (session.status !== 200) throw new Error('Accounts session required')
const { csrf_token } = await session.json()
const result = await fetch('/api/v1/retrieval/search', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf_token },
  body: JSON.stringify({ query: 'RAG', method: 'keyword', top_k: 5 })
})
if (!result.ok) throw new Error(String(result.status))
const matches = await result.json()
```

### Xử lý lỗi

Phản hồi thành công trả trực tiếp object hoặc danh sách theo từng route. Một số thao tác trả 204 và không có body. Đọc HTTP status trước khi giải mã. Lỗi web thường có `detail`. Proxy và callback có thể dùng định dạng khác.

| HTTP | Cách xử lý |
| --- | --- |
| 400 / 422 | Kiểm tra thao tác, tham số, JSON và giới hạn trong OpenAPI |
| 401 / 403 | Đọc lại phiên, kiểm tra Origin, quyền và CSRF. Không tự lặp lệnh ghi |
| 404 / 409 | Kiểm tra phạm vi đọc, phiên bản dữ liệu, trạng thái tài khoản hoặc cấu hình kênh |
| 413 / 415 | Giảm kích thước hoặc gửi đúng kiểu nội dung |
| 429 | Chờ theo `Retry-After` khi có, kiểm tra quota |
| 500 / 503 | Tra mã yêu cầu, [readiness và logs](Operations/Monitoring.md). Không lặp tự động thao tác tính phí |

## Hỏi đáp theo nguồn

Gửi `POST /api/v1/chat/query` với JSON và bằng chứng phiên như ví dụ tìm kiếm. Thêm `Accept: text/event-stream` để nhận SSE. Thay `demo-rag` bằng mã bài được phép đọc hoặc bỏ trường ghim.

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

**HTTP 200 với `grounded: false` là kết quả hợp lệ** khi thiếu bằng chứng. Danh sách trích dẫn rỗng và `answer` có thể rỗng. Trong accounts, bước nhận câu hỏi có thể trả 503 trước khi gọi mô hình nếu người hỏi không có bài nào được phép đọc.

#### Dòng sự kiện SSE

Mỗi sự kiện gồm dòng `event:`, dòng `data:` chứa JSON UTF-8 và một dòng trống. Backend kiểm tra toàn bộ câu trả lời trước khi chia nhỏ để gửi. Client đọc đến `done` hoặc `error`.

| Sự kiện | Dữ liệu và cách xử lý |
| --- | --- |
| `meta` | Nhận `conversation_id` và `phase: "retrieving"` ngay khi bắt đầu. |
| `token` | Nối nguyên văn `text`, giữ khoảng trắng và xuống dòng. Có thể không có sự kiện này. |
| `done` | Thay nội dung tạm bằng phản hồi hoàn chỉnh có cùng cấu trúc với JSON ở trên. |
| `error` | Kết thúc với `code` là `not_found`, `invalid_request`, `access_revoked` hoặc `unavailable` và thông báo an toàn trong `message`. |

#### Lỗi trước khi mở luồng

Máy chủ trả JSON có trường `detail`. Sau khi gửi `meta`, lỗi xử lý được báo bằng sự kiện `error`. Ví dụ, nếu bài ghim bị xoá giữa lượt hỏi, client bỏ ghim khi nhận `not_found`.

| HTTP | Nguyên nhân |
| --- | --- |
| 400 | Mã hội thoại sai định dạng hoặc câu hỏi vi phạm giới hạn cấu hình QA. |
| 401 / 403 | Thiếu xác thực hợp lệ hoặc origin bị từ chối. |
| 404 | Không tìm thấy bài đã ghim hoặc bài đã bị xoá. |
| 413 / 415 | Thân yêu cầu quá lớn hoặc kiểu nội dung khác `application/json`. |
| 422 | JSON sai cấu trúc, trường thừa, câu hỏi rỗng hoặc trường vượt giới hạn. |
| 429 | Hết hạn mức chat trong ngày UTC. |
| 503 | Chat, truy xuất hoặc LLM tạm thời không khả dụng, hoặc câu trả lời không qua kiểm tra. |

Phản hồi dùng `Cache-Control: no-store`. API không trả prompt, nội dung ngữ cảnh nội bộ hay chi tiết ngoại lệ.

## Admin dashboard

Trong accounts, mở `/admin` với quyền Admin. `/admin/notifications` theo dõi giao nhận, `/admin/integrations` điều khiển kênh và `/admin/accounts` quản lý tài khoản. Trong legacy, chỉ người có Basic đã cấu hình mới sửa được trạng thái kênh. Legacy không cung cấp quản lý tài khoản, metrics và readiness chi tiết.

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

## Webhooks

### Brevo và hủy đăng ký

Khi bật callback email, [router Brevo](../app/api/routes/email_webhook.py) nhận `POST /api/webhook/brevo` với `X-Brevo-Secret` và một object hoặc danh sách 1–100 sự kiện có `event`, `email`, `message-id`. Kết quả có `received` và `applied`. Sai secret trả 401, payload không hợp lệ trả 422, SQLite bận có thể trả 429.

`GET /api/email/unsubscribe?token=…` hiển thị trang xác nhận. Gửi `POST` tới cùng đường dẫn với chính token đó để yêu cầu hủy. Không ghi query, token, thông tin xác thực hay địa chỉ người nhận vào log. Trình xác thực môi trường triển khai hiện yêu cầu tắt callback, đăng ký và gửi thật.

### Hỏi đáp qua Zalo OA

`POST /api/webhook/zalo` nhận JSON UTF-8 tối đa 65.536 byte. Route ẩn khỏi OpenAPI. POST đúng đường dẫn này được miễn Basic Auth và kiểm tra Origin của web. Máy chủ vẫn kiểm tra Host, chữ ký, thời gian, app, OA và chủ tài khoản. Giữ nguyên từng byte của JSON qua reverse proxy. Tắt ghi body, header xác thực và thông tin người nhận ở proxy lẫn APM.

| HTTP | Ý nghĩa |
| --- | --- |
| 200 | Đã nhận vào hàng chờ, trùng sự kiện đã ghi hoặc bỏ qua loại sự kiện khác |
| 400 / 413 / 415 | JSON hoặc trường dữ liệu sai, quá lớn, sai loại nội dung |
| 401 / 403 | Chữ ký thiếu, sai hoặc hết hạn, sai đích hoặc người gửi, hoặc chính sách dữ liệu từ chối |
| 429 / 503 | Hết hạn mức, chưa bật, thiếu phụ thuộc, DB bận hoặc hết chỗ |

Handler trả hai cờ boolean `ok` và `duplicate`. Lỗi từ middleware có thể dùng định dạng lỗi chung. Phản hồi HTTP 200 chỉ xác nhận tiếp nhận. Worker có thể trả lời sau đó hoặc ghi nhận gián đoạn. Tin nhắn thiếu bằng chứng nhận được thông báo ngắn. Nếu QA lỗi, worker chỉ thử gửi một lời xin lỗi trước lần gửi đầu tiên.

### Cấu hình và cấp quyền

Cả hai luồng mặc định tắt. Dùng Settings từ môi trường hoặc `.env` riêng trên máy chạy dịch vụ. Không commit bí mật, bản sao cơ sở dữ liệu hay mẫu tin nhắn thật.

- Cấu hình chung gồm `ZALO_APP_ID`, `ZALO_OA_ID`, `ZALO_ACCESS_TOKEN` và `ZALO_ID_HASH_KEY`. Giữ ID dạng chuỗi kể cả số 0 ở đầu. Tạo khóa HMAC riêng ngẫu nhiên và ổn định. Khi đổi khóa cần đối soát và chuyển đổi định danh cũ để tránh gửi trùng.
- Hỏi đáp cần `WEB_ENABLED=true` trong `.env.web`, HTTPS, Host hợp lệ, dịch vụ chat, `ZALO_OWNER_ID` và `ZALO_WEBHOOK_SECRET` chứa **OA secret key**. Không dùng `ZALO_APP_SECRET` hoặc access token thay thế. Chỉ bật `ZALO_WEBHOOK_ENABLED=true` sau khi hoàn tất kiểm tra bên dưới. Đặt lại false và khởi động lại để tắt.
- Mặc định `ZALO_ALLOW_REMOTE_QA=false` yêu cầu Ollama cục bộ cho cả LLM và embedding, kể cả cấu hình dự phòng. Chỉ chuyển sang true khi đã duyệt việc chuyển dữ liệu tới mọi dịch vụ liên quan. Dùng chung giới hạn QA và ngân sách LLM của ứng dụng.
- Luồng chủ động dùng `ZALO_RECIPIENT_ID` riêng. Bỏ `zalo` khỏi `NOTIFICATION_ENABLED_CHANNELS` để tắt. Thêm tên kênh không cấp quyền gửi. Cần nguồn bằng chứng nội bộ xác nhận từng tin, UID, OA, mục đích, tương tác còn hiệu lực, người nhận không chặn và không phát sinh phí. Bản này chưa nối nguồn cấp quyền thật. Khi thiếu bằng chứng, kết quả là `policy_not_verified`. Không dùng webhook hay trạng thái theo dõi làm căn cứ phát bản tin.
- Trước khi bật thật, đối chiếu khóa và mẫu chữ ký OA độc lập, quyền ứng dụng, phiên bản API, giới hạn ký tự, thời hạn ACK và lịch phát lại, chính sách dữ liệu, quota và phí từng loại tin. Giữ luồng liên quan tắt nếu chưa xác minh. Kiểm thử tự động chỉ dùng dữ liệu và transport giả cho OA.

### Vận hành và đối soát

Dùng một tiến trình sở hữu worker cho mỗi SQLite bền vững trên đĩa cục bộ. Worker giữ câu hỏi trong RAM. Cấu hình mặc định gồm `ZALO_REPLAY_SECONDS=300`, `ZALO_QUEUE_SIZE=8`, `ZALO_WORKER_COUNT=1`, `ZALO_USER_PER_MINUTE=5`, `ZALO_GLOBAL_PER_MINUTE=10`. Theo dõi tần suất 429/503, chi phí LLM, hạn mức OA và các lượt bị gián đoạn. Không tăng cửa sổ thời gian để xử lý lỗi chữ ký.

- Đối chiếu `zalo_events.delivery_id` với `GET /api/v1/notifications?channel=zalo` và `GET /api/v1/notifications/{delivery_id}`. Xem riêng `qa_status` và trạng thái giao tin. `accepted` nghĩa là OA đã nhận lệnh.
- Khi gặp `interrupted`, `sending` tồn đọng hoặc `unknown`, đối chiếu với OA trước mọi quyết định gửi lại. Không xóa khóa để thử lại. Sau khi tiến trình dừng, câu hỏi chưa xử lý không thể khôi phục. Khi khởi động, worker đánh dấu việc dang dở và dọn sự kiện đã hoàn tất với kết quả accepted sau 30 ngày, giữ khóa giao tin. Xác minh khoảng này dài hơn lịch gửi lặp thực tế.
- Nếu OA từ chối quyền hoặc token, client dừng gửi và ghi cảnh báo đã lọc. Tắt luồng, thay token thủ công trong kho bí mật, khởi động lại và xác minh quyền đúng OA. Chỉ mở lại cho lượt hợp lệ tiếp theo. Probe riêng dùng GET `/v2.0/oa/getoa` với quyền quản lý thông tin OA, tối đa 3 giây. Gửi tin Tư vấn dùng POST `/v3.0/oa/message/cs`, giới hạn nội bộ 1.900 ký tự sau định dạng.

Tham khảo [sự kiện nhận tin](https://developers.zalo.me/docs/official-account/webhook/tin-nhan/su-kien-nguoi-dung-gui-tin-nhan), [tin Tư vấn](https://developers.zalo.me/docs/official-account/tin-nhan/tin-tu-van/gui-tin-tu-van-dang-van-ban), [thông tin OA](https://developers.zalo.me/docs/official-account/quan-ly/quan-ly-thong-tin-oa/lay-thong-tin-zalo-official-account) và [mã lỗi OA](https://developers.zalo.me/docs/official-account/phu-luc/ma-loi).

### ZaloWebhookPayload

| Trường | Kiểu | Ý nghĩa |
| --- | --- | --- |
| `app_id`, `recipient.id` | String | Ứng dụng và OA nhận sự kiện |
| `event_name` | String | Chỉ xử lý `user_send_text` |
| `sender.id` | String | UID chủ dự án đã cấu hình |
| `message.msg_id` | String | Khóa tin nhắn để chống xử lý trùng |
| `message.text` | String | Câu hỏi theo giới hạn QA |
| `timestamp` | String | Thời gian Unix theo mili giây |

## MCP chỉ đọc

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

## Gọi API ngoài từ job nội bộ

`ExternalAPIService` chỉ nhận mã thao tác đã duyệt. Không có route FastAPI nhận URL.
`EXTERNAL_API_ENABLED=false` và danh mục thao tác trống trong bản phát hành này.
Chỉ bật sau khi đã duyệt host HTTPS, IP công khai, đường dẫn, schema, quyền token
và khả năng chống gửi trùng tại đối tác. Không tự theo redirect.
Dùng `request_validated` để nhận dữ liệu đúng schema cùng mã yêu cầu, mã HTTP,
số lần thử và thời gian. `request_json` chỉ lấy dữ liệu. Khi POST có trạng thái
`unknown`, đối soát với đối tác trước khi gửi lại. Không suy ra thất bại từ timeout.

## Phiên và tài khoản

`GET /api/v1/auth/session` trả 204 khi chạy legacy, hoặc 200 với `viewer`, `csrf_token` và các cờ tính năng trong accounts. `viewer: null` là Guest. Nếu không đọc được phiên, giao diện dừng lại thay vì tự mở legacy. Xem [cách thiết lập, chuyển feedback và phục hồi](Accounts.md).

### Xác thực

| Thao tác dưới `/api/v1/auth` | Body | Khi thành công |
| --- | --- | --- |
| POST login | email, password | 200, cookie và CSRF mới |
| POST logout hoặc logout-all | `{}` | 204, kết thúc phiên hiện tại hoặc mọi thiết bị |
| POST register | email | 202, thông báo chung khi được bật |
| POST verify-email | token, display_name, password | 201, sau đó đăng nhập |
| POST forgot-password | email | 202, thông báo chung khi được bật |
| POST reset-password | token, new_password | 204, đăng nhập lại |
| POST reauthenticate | current_password | 200, cookie và CSRF mới |

Trong accounts, mọi POST hoặc PUT của trình duyệt dưới `/api/v1` cần Origin chính xác, `Content-Type: application/json` và đúng một `X-CSRF-Token` từ phiên hiện hành, kể cả lúc chưa đăng nhập. Không thêm query vào các route xác thực phiên. Client đính kèm bằng chứng cả với GET đọc dữ liệu để phát hiện tab dùng phiên cũ. Bằng chứng Guest có hạn 10 phút. Phiên hết hạn sau 30 phút không hoạt động hoặc tối đa 12 giờ. Việc tự kiểm tra phiên không kéo dài thời gian này.

Liên kết xác minh đăng ký có hạn 30 phút, đặt lại mật khẩu 15 phút. Token nằm trong fragment và chỉ được dùng một lần qua form. Không ghi token hay cookie vào log. Thư tài khoản dùng Brevo và cần tắt tracking. Đăng ký mặc định đóng.

### Phạm vi và giới hạn

- Guest và User chỉ thấy nguồn khớp chính xác cặp `source_type`, `source_name` trong `WEB_PUBLIC_SOURCES`. Ví dụ `[{"source_type":"rss","source_name":"Example"}]`. Chỉ nhận `rss`, `github`, `huggingface`. Danh sách rỗng ẩn toàn bộ. Admin đọc được mọi nguồn đang hoạt động.
- Tìm kiếm xếp hạng và bài liên quan dùng chung giới hạn 30 lượt/phút/IP khách hoặc 60 lượt/phút/tài khoản. Bài liên quan của khách dùng BM25. Tài khoản đăng nhập dùng vector.
- `GET /api/v1/me/quota` trả `used`, `limit` và `reset_at`. Giới hạn mặc định 20 câu/ngày theo `WEB_CHAT_DAILY_LIMIT`, làm mới lúc 00:00 UTC. Giá trị 0 chặn chat. JSON và SSE đều tính một lượt ngay khi được nhận, kể cả khi ngắt kết nối sau đó. Ngân sách nhà cung cấp vẫn áp dụng.
- Admin cũng chỉ xem feedback và quota cá nhân của mình. Quyền web không cấp quyền CLI, MCP, email hay Zalo.

### Thay đổi tài khoản

Người dùng chỉ sửa `display_name` qua hồ sơ. Đổi mật khẩu với `current_password` và `new_password` sẽ kết thúc mọi phiên. Tùy chọn `email_digest` thể hiện đồng ý nhận bản tin, trạng thái thực tế còn phụ thuộc kênh và suppression.

Admin xem danh sách với địa chỉ đã che, lọc theo vai trò, trạng thái và cursor. Các thao tác quản lý cần xác thực trong 5 phút gần nhất. Đổi vai trò (`user`, `admin`), trạng thái (`active`, `disabled`) hoặc thu hồi phiên sẽ vô hiệu hóa phiên và mã đặt lại của đối tượng. Tự hạ quyền, tự khóa hoặc loại bỏ Admin hoạt động cuối cùng trả 409. Lọc sự kiện bảo mật theo ngày UTC, thao tác, kết quả và cursor. Bản ghi quá 90 ngày được dọn theo đợt khi có sự kiện mới.

### Duyệt bản tin

Trên máy riêng với đúng SQLite, thay ngày và ID Admin thật rồi chạy

```bash
python -m scripts.manage_accounts review-digest --date YYYY-MM-DD --admin-id ADMIN_UUID
```

Đọc toàn bộ nội dung, bằng chứng và liên kết trước khi nhập `APPROVE`. CLI kiểm tra lại snapshot và Admin. Khi đọc, backend đối chiếu dấu vân tay, quyền nguồn và bằng chứng. Thiếu bằng chứng, liên kết không an toàn hoặc dữ liệu tổng hợp không đủ thành viên có thể chặn công khai. Duyệt không tự gửi thư.

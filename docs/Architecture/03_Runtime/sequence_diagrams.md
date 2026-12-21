# Các tương tác theo thời gian

## Mở trang và tìm kiếm

```mermaid
sequenceDiagram
  participant UI as Trình duyệt
  participant API as FastAPI
  participant DB as SQLite
  participant Index as Chỉ mục
  UI->>API: GET /api/v1/auth/session
  alt Legacy
    API-->>UI: 204
  else Accounts
    API->>DB: Xác minh phiên nếu có
    API-->>UI: Viewer hoặc Guest và CSRF
    UI->>API: POST retrieval/search với CSRF
    API->>DB: Hạn mức và ID được phép
    API->>Index: Xếp hạng trên tập ID
    Index-->>API: Các ứng viên
    API-->>UI: Kết quả trong phạm vi
  end
```

Nếu bước kiểm tra phiên thất bại, [SessionGate](../../../web/src/pages/auth/SessionGate.tsx) hiển thị nút thử lại. Với Guest, chỉ dùng keyword. Khi chuyển người dùng, cache và trạng thái hội thoại cũ được xóa.

## Webhook hỏi đáp OA khi được bật

```mermaid
sequenceDiagram
  participant OA as Zalo OA
  participant API as Webhook
  participant Store as SQLite
  participant Worker as Worker
  OA->>API: Sự kiện ký trên body gốc
  API->>API: Kiểm tra chữ ký, thời gian và chủ OA
  API->>Store: Kiểm tra sự kiện và hạn mức
  alt Mới và được nhận
    API->>Worker: Đưa vào hàng đợi RAM
    API-->>OA: Xác nhận tiếp nhận
    Worker->>Worker: Hỏi đáp theo chính sách
    Worker->>OA: Gửi câu trả lời
    Worker->>Store: Ghi kết quả
  else Đã xử lý
    API-->>OA: Báo trùng
  end
```

Sơ đồ chỉ mô tả sự kiện hợp lệ. Chữ ký sai, thiếu quyền, hết quota hoặc hàng đợi đầy có mã lỗi riêng trong [webhook reference](../../API.md#webhooks). Lượt nhận HTTP thành công chưa xác nhận tin trả lời đã đến.

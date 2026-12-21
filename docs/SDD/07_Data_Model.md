# 07 · Mô hình dữ liệu

SQLite lưu bản ghi nghiệp vụ. Qdrant chứa điểm vector liên kết theo ID bài. BM25 là chỉ mục từ khóa cục bộ có thể dựng lại từ SQLite. Để phục hồi đúng mốc cần cả bản sao SQLite, snapshot Qdrant tương thích và trạng thái xử lý. Không coi backup của một thành phần là backup toàn hệ thống.

## Dữ liệu bài viết

| Trường của [KnowledgeObject](../../app/models/knowledge_object.py) | Ý nghĩa |
| --- | --- |
| `id` | Mã bài trong kho, dùng để tra chi tiết, nối chỉ mục và kiểm tra trích dẫn |
| `source_type`, `source_name`, `external_id` | Nguồn và định danh đầu vào. Hai trường đầu cũng xác định phạm vi đọc web |
| `source_url`, `title`, `content_text` | URL nguồn, tiêu đề và văn bản đã chuẩn hóa |
| `metadata` | [Kết quả trích xuất](../../app/models/metadata.py) gồm summary, topics, entities và relevance_score, lưu ở `metadata_json` |
| `content_hash` | Dấu vết nội dung phục vụ đối chiếu thay đổi, khác với ID và khóa checkpoint |
| `published_at`, `fetched_at` | Ngày công bố có thể thiếu. Digest dùng thời điểm thu thập khi cần |
| `created_at`, `updated_at` | Vòng đời bản ghi trong kho |
| `parser_version`, `normalizer_version`, `extractor_version` | Phiên bản từng bước xử lý, độc lập phiên bản phần mềm |
| `github_stars` | Tùy chọn, số không âm nếu có |

[Lược đồ SQLite](../../app/storage/knowledge/schema.py) có thêm `deleted_at`. Mọi truy vấn công khai phải loại bản ghi đã xóa mềm. Các trường vector tùy chọn trong model không thay thế collection. ID nguồn và hash có chỉ mục tra cứu, không tự suy ra ràng buộc UNIQUE.

## Quan hệ nghiệp vụ

```mermaid
flowchart TD
  A["accounts"] --> S["web_sessions"]
  A --> F["account_feedback"]
  A --> Q["chat_quota"]
  K["knowledge_objects"] --> F
  K --> Q["pending_index_updates"]
  K --> C["content_analyses"]
  K --> I["importance_scores"]
  C --> D["daily_digests"]
  I --> D
  T["intelligence_documents"] --> D
  D --> R["digest_reviews"]
  D --> N["notification_deliveries"]
```

Sơ đồ biểu diễn quan hệ logic. Một số đầu vào được đóng gói thành snapshot JSON, nên không phải mọi cạnh đều có khóa ngoại.

| Nhóm bảng | Vai trò và vòng đời |
| --- | --- |
| `pending_index_updates` | Mỗi ID bài có tối đa một yêu cầu đồng bộ. Một thay đổi mới tạo số thứ tự mới để lần xác nhận cũ không xóa nhầm. Xem [cách phục hồi](../Architecture/03_Runtime/data_flow.md#xử-lý-lệch-chỉ-mục) |
| `content_analyses`, `cross_source_groups`, `discovered_patterns`, `pattern_snapshots` | Kết quả từng bài, nhóm và lịch sử mẫu. Giữ ID nguồn để đối chiếu |
| `trend_runs`, `trend_snapshots`, `importance_scores` | Các lượt tính xu hướng và điểm quan trọng. Điểm quan trọng khác độ liên quan trong metadata |
| `insight_runs`, `insights`, `intelligence_documents` | Insight, bằng chứng và tài liệu tổng hợp dùng làm đầu vào bản tin |
| `daily_digests`, `digest_reviews` | Nội dung theo ngày và dấu vân tay riêng của bản được duyệt. Xác minh lại [trước khi hiển thị](../../app/services/identity/reviews.py) |
| `accounts`, `identity_state`, `web_sessions`, `account_challenges`, `identity_limits` | Danh tính, trạng thái kích hoạt, phiên, mã dùng một lần và hạn mức. Xem [schema](../../app/storage/knowledge/identity_schema.py) |
| `account_feedback`, `chat_quota` | Khóa theo tài khoản và bài hoặc ngày UTC. Phiếu cá nhân không ghi đè điểm dùng chung |
| `security_events`, `security_changes` | Dấu vết thay đổi và kết quả. Hạn chế quyền xem, dọn theo đợt |
| `subscribers`, `account_delivery_preferences`, `account_suppression` | Địa chỉ, đồng ý nhận và điều kiện chặn. Không tái kích hoạt chỉ vì restore bản cũ |
| `email_deliveries`, `email_events`, `notification_deliveries`, `notification_pauses`, `zalo_events` | Lịch sử gửi, phản hồi, trạng thái kênh và chống trùng |
| `llm_logs` | Dữ liệu phục vụ báo cáo sử dụng. Bảo vệ toàn bộ DB kể cả khi chỉ xuất tổng số |

Một số bảng được tạo khi kích hoạt tính năng tương ứng. Khi chuyển chế độ, dùng [quy trình tài khoản](../Accounts.md) để đưa `user_feedback` về đúng chủ. Không tự sao chép bảng hoặc sửa cờ kích hoạt.

## Vòng đời chỉ mục

1. Ghi và kiểm tra bài theo ID. Khi xử lý lại, phân biệt cập nhật với bản ghi trùng nội dung.
2. Dùng cùng cấu hình embedding cho tài liệu và truy vấn. Vector đi vào collection `knowledge_objects`. BM25 dùng dữ liệu văn bản và metadata cục bộ.
3. Hạn chế ứng viên theo SQLite khi đọc. Một điểm vector tồn tại không chứng minh bài còn công khai.
4. Nếu đồng bộ một phần, kiểm tra số lượng **và** ID mẫu ở từng kho. [Khôi phục trên đích mới](../Operations/BackupRestore.md) rồi kiểm tra lại quyền, phiên, snapshot và lịch.

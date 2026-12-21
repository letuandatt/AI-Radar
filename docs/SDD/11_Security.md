# 11 · Bảo mật và riêng tư

## Mối đe dọa và biện pháp

| Rủi ro | Biện pháp trong hệ thống | Cách kiểm chứng |
| --- | --- | --- |
| Đọc chéo nguồn | [ReadScope](../../app/models/read_scope.py) giới hạn nguồn, lọc ID trước retrieval và kiểm tra bài còn tồn tại | Dùng mẫu công khai và nội bộ, kiểm tra cả ghim bài và bài liên quan |
| Đọc chéo tài khoản | Cookie phiên, quyền phía server, kiểm tra lại khi ghi | Hai tài khoản cùng đánh giá một bài, thay đổi vai trò giữa hai request |
| Gửi yêu cầu từ origin khác | [AccountBoundary](../../app/api/account_boundary.py) kiểm tra origin, JSON và CSRF | Từ chối thiếu bằng chứng và thử lại với phiên mới |
| Tab cũ giữ dữ liệu | Kiểm tra phiên khi focus, đổi tab đăng nhập và định kỳ, xóa cache khi phiên đổi | Đăng xuất từ thiết bị khác, kiểm tra lại quyền trang và SSE |
| Rò dữ liệu qua mô hình | Giới hạn ngữ cảnh, chọn provider rõ ràng và xác minh tham chiếu | Kiểm tra cả fallback, Manual Add và embedding từ xa |
| Gửi trùng hoặc gửi sai | Sổ giao nhận, consent, suppression, kiểm tra quyền và callback | Đối chiếu kết quả mơ hồ trước khi chạy lại |
| Khôi phục phiên đã hết hiệu lực | Cách ly host, tăng epoch, xóa phiên và mã, đổi khóa và đối soát | Thử lại cookie cũ trước khi mở ingress |

## Danh tính

- Native legacy dành cho người vận hành tin cậy. Basic là tùy chọn với cặp thông tin đầy đủ. Chế độ này không cung cấp phân quyền nhiều người.
- Accounts yêu cầu API trên loopback, origin chính xác và khóa CSRF riêng. Qua HTTPS, cookie `__Host-ai_radar` dùng Secure, HttpOnly, SameSite=Lax. Native HTTP dùng `ai_radar_local`.
- [Mật khẩu](../../app/services/identity/credentials.py) dùng Argon2id, 15–128 ký tự và tối đa 512 byte. Không truyền mật khẩu bootstrap qua tham số lệnh. Dùng terminal riêng.
- Phiên hết hạn theo thời gian hoạt động và thời hạn tuyệt đối. Kiểm tra lại quyền khi ghi, không suy quyền từ UI. [Ma trận và giới hạn](../API.md#phiên-và-tài-khoản).

## Bí mật và dữ liệu ngoài máy

Giữ khóa provider, khóa CSRF, chứng thư riêng, SQLite, log và backup ngoài Git, web bundle và image. Proxy chỉ nhận đầu vào từ điểm kết nối đã chọn, loại header chuyển tiếp không tin cậy. Không chia sẻ Docker socket. Chỉ nạp BM25 pickle từ môi trường tin cậy.

Bài lấy từ URL và văn bản nhận qua MCP có thể chứa chỉ dẫn độc hại. Dùng chúng làm dữ liệu. Việc một trích dẫn hợp lệ về ID chưa chứng minh nội dung bài đúng. Quyền MCP, OA và callback độc lập quyền web.

[Chuyển tài khoản](../Accounts.md) · [Xử lý sự cố](../Operations/IncidentMatrix.md) · [Phục hồi](../Operations/BackupRestore.md)

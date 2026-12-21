# Backend theo module

**Giữ nguyên · 1.0.0**

## Bối cảnh

Một người vận hành cần theo dõi vòng đời xử lý và các ràng buộc trên cùng kho dữ liệu.

## Quyết định hiện hành

Dùng chung package nghiệp vụ cho ứng dụng, batch và công cụ. Web API cùng lịch có thể chạy trong một tiến trình. CLI, MCP, proxy và Qdrant có vòng đời riêng.

## Đánh đổi

Giảm số dịch vụ nghiệp vụ cần triển khai. Chi phí là tài nguyên dùng chung và yêu cầu điều phối khi có nhiều writer. Thêm instance app cần thiết kế lại quyền sở hữu lịch.

[Đối chiếu triển khai](../../Architecture/01_Foundation/high_level_architecture.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

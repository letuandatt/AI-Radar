# Bản đồ mã nguồn AI-Radar

[Trung tâm tài liệu](README.md) · [Tra theo tính năng](Architecture/02_Structure/source_mapping.md) · [Kiến trúc](Architecture/README.md)

## Điểm vào

| Muốn thay đổi | Bắt đầu ở | Kiểm tra thêm |
| --- | --- | --- |
| Khởi động và dừng | [app/main.py](../app/main.py) | [Registry và lịch](../app/core/application.py) |
| API | [factory.py](../app/api/factory.py) | [Wiring runtime](../app/api/bootstrap.py), [quyền](../app/services/identity/policy.py), [OpenAPI](../web/openapi.json) |
| Web | [main.tsx](../web/src/main.tsx), [App.tsx](../web/src/App.tsx) | [SessionGate](../web/src/pages/auth/SessionGate.tsx), [màn hình](../web/src/pages), [mocks](../web/src/mocks) |
| Dữ liệu và tìm kiếm | [Repository bootstrap](../app/services/repository/bootstrap.py) | [SQLite](../app/storage/knowledge), [BM25](../app/storage/search), [vector](../app/storage/vector) |
| Tích hợp | [Adapters](../app/integrations), [MCP](../app/mcp) | [Chính sách từng kênh](SDD/09_External_Integrations.md) |
| Phiên bản | [VERSION](../app/version.py), [package](../web/package.json), [lockfile](../web/package-lock.json) | Sinh lại schema và client, chạy [kiểm tra](SDD/12_Testing_Strategy.md) |

## Backend

| Thư mục | Trách nhiệm |
| --- | --- |
| [config](../app/config) | Settings, giới hạn QA, chấm điểm và chính sách thông báo |
| [core](../app/core) | Vòng đời, registry, scheduler, metrics, retry và log |
| [fetchers](../app/fetchers) | Parser, registry và cơ chế khám phá nguồn |
| [models](../app/models) | Kiểu dữ liệu dùng chung, phạm vi đọc và mô hình bài |
| [pipelines](../app/pipelines) | Điều phối thu thập, xử lý và phân tích |
| [services](../app/services) | Nghiệp vụ từ chuẩn hóa, phân tích, xếp hạng đến QA, danh tính và vận hành |
| [storage](../app/storage) | Lược đồ, giao dịch, trạng thái và các chỉ mục |
| [api/v1](../app/api/v1) | Route trình duyệt, quota, tài khoản và quản trị |
| [prompts Python](../app/prompts) | Nạp mẫu, dựng nội dung và ánh xạ ID |
| [Mẫu prompt](../prompts) và [email](../app/templates/email) | Dữ liệu runtime. Thay đổi prompt phải kiểm tra [golden](../tests/prompts/golden) |

## Công cụ và môi trường

| Nhóm | Tệp hoặc thư mục |
| --- | --- |
| Dữ liệu | [update_knowledge](../scripts/update_knowledge.py), [send_digest](../scripts/send_digest.py), [manage_accounts](../scripts/manage_accounts.py), [mcp_server](../scripts/mcp_server.py) |
| Frontend | [Vite](../web/vite.config.ts), [Orval](../web/orval.config.ts), [API client](../web/src/api), [store](../web/src/store), [ảnh mẫu](../assets/images) |
| Build | [Dockerfile](../Dockerfile), [.dockerignore](../.dockerignore), [entrypoint và proxy](../docker) |
| Topology | [Compose local](../docker-compose.yml), [override Qdrant native](../docker-compose.dev.yml), [override HTTPS](../docker-compose.prod.yml) |
| Bàn giao | [Shell trên host](../deploy), [CLI Python](../scripts), [hướng dẫn](Operations/Runbook.md) |
| Chất lượng | [tests](../tests), [qg.bat](../qg.bat), [GitHub Actions](../.github/workflows), [pyproject](../pyproject.toml) |

## Dữ liệu cần giữ ngoài Git

Ở native, đường dẫn mặc định có thể nằm ngay dưới `app/storage` cùng mã Python. Không xóa cả thư mục khi cần làm mới dữ liệu. Xác định `SQLITE_PATH`, `BM25_INDEX_PATH`, trạng thái lịch, đường dẫn metrics và Qdrant trước khi chuyển môi trường. Docker dùng volume `app_data` và `qdrant_data` theo tên project. Xem [chuyển dữ liệu](Deployment.md#transfer-or-upgrade-without-overwriting-the-source).

Giữ khóa, file `.env` thật, SQLite và sidecar, vector, log, backup, bản ký và dữ liệu tài khoản ngoài commit, image và web bundle. Chỉ chia sẻ các tệp `.example` đã loại bí mật.

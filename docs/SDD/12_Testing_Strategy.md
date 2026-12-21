# 12 · Chiến lược kiểm thử

Từ thư mục gốc, dùng Python 3.12 và Node.js 22.12 trở lên. CI web dùng Node.js 24. Dùng môi trường riêng với fixture, không đưa khóa thật vào test thông thường.

## Kiểm tra tương đương Quality

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
ruff format --check .
ruff check .
python -m mypy app
python -m scripts.export_openapi
git diff --exit-code -- web/openapi.json
python -m pytest -q -m "not integration"
npm --prefix web ci
npm --prefix web run check
git diff --exit-code -- web/src/api
```

[quality.yml](../../.github/workflows/quality.yml) chạy Python quality và Web quality khi push branch, mở/cập nhật PR hoặc chạy thủ công. `npm run check` sinh client và mocks, chạy Vitest, kiểm tra TypeScript và build. Khi chủ ý đổi contract, duyệt và commit cả schema và code sinh ra trước khi yêu cầu diff sạch.

[qg.bat](../../qg.bat) trên Windows chạy Ruff, pytest và mypy. Nó có thể sửa định dạng và lint trong working tree, gọi pytest không lọc marker và không chạy web. Xem `git diff` sau khi dùng.

## Kiểm tra tập trung

| Phạm vi | Lệnh hoặc hướng dẫn |
| --- | --- |
| Hợp đồng và phân quyền | `python -m pytest tests/api tests/e2e/test_v08_access.py -q` |
| Trích dẫn và prompt | `python -m pytest tests/prompts tests/services/qa -q -m "not integration"` |
| Deploy và lịch | `python -m pytest tests/deployment tests/e2e/test_v1_smoke.py -q -m "not integration"` |
| Kế hoạch batch | `python -m scripts.update_knowledge --dry-run` và `python -m scripts.send_digest --dry-run` |
| Container local | [Yêu cầu Docker, Playwright và Chromium](../Deployment.md#run-container-validation) |
| HTTPS và khôi phục | [Runbook](../Operations/Runbook.md), hai tài khoản thử, Admin và dữ liệu cách ly |

## Diễn giải CI

- [container.yml](../../.github/workflows/container.yml) lọc theo đường dẫn và hỗ trợ chạy thủ công. Kiểm tra build context, image app/proxy, browser, HTTPS riêng, backup mã hóa và phục hồi trên Ubuntu AMD64 và ARM64. Thay đổi chỉ ở Markdown tài liệu không tự kích hoạt workflow này.
- [qa_prompt_tests.yml](../../.github/workflows/qa_prompt_tests.yml) chạy theo thay đổi prompt, QA và các đường dẫn đã khai báo trên Windows và Linux.
- [Knowledge Update](../../.github/workflows/knowledge_update.yml) và [Daily Digest](../../.github/workflows/daily_digest.yml) là thao tác thủ công dry-run. Thành công chỉ chứng minh CLI nhận kế hoạch. `update_knowledge` nạp [Settings trước dry-run](../Architecture/03_Runtime/knowledge_update_pipeline.md#ví-dụ-an-toàn). Workflow Knowledge Update hiện chưa truyền ba biến bắt buộc nên có thể lỗi trên runner sạch.
- Kiểm tra phụ thuộc thật phải ghi rõ precondition và ca bỏ qua. Kết quả mock không xác nhận OAuth, gửi thư, giá mô hình, máy dự phòng độc lập hoặc tải trong 24 giờ.

[Ghi bằng chứng phát hành](../Operations/ReleaseChecklist.md).

# Tách thiết lập theo môi trường

**Điều chỉnh · 1.0.0**

## Bối cảnh

Một file cấu hình chung dễ làm lẫn địa chỉ host, cấu hình container và khóa dịch vụ.

## Quyết định hiện hành

Settings, WebConfig và EmailConfig đọc nhóm biến riêng. Compose nhận env theo profile. Profile HTTPS có allowlist, kiểm tra origin, khóa và dịch vụ phải tắt.

## Đánh đổi

Phải kiểm tra cả môi trường của tiến trình và cấu hình Compose. Chỉ dùng ví dụ đã loại bí mật trong Git. Không đưa file thật vào frontend hoặc report.

[Đối chiếu triển khai](../../Architecture/04_Operations/configuration.md) · [Chỉ mục quyết định](../08_Decision_Map/decision_index.md)

# Thư Mục Thử Nghiệm Tách Biệt (`experiments/`)

Đây là **nơi duy nhất** chứa các kịch bản backtest mới, thử nghiệm tham số, hoặc nghiên cứu chiến lược mới trong tương lai, tách biệt hoàn toàn với mã nguồn chạy chính tại `src/`.

## Quy Tắc Sử Dụng
1. Luôn tạo nhánh Git thử nghiệm trước khi chỉnh sửa hoặc thêm thử nghiệm mới:
   ```powershell
   git checkout -b exp/<ten-thu-nghiem>
   ```
2. Không sửa trực tiếp các tệp lõi trong `src/` khi chưa bật `ALLOW_UNFROZEN_DEV=1` ở môi trường test và không bao giờ merge vào `main` nếu chưa có xác nhận hợp nhất từ chủ sở hữu.

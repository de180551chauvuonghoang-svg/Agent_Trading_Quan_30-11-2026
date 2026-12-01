# QUY TẮC BẮT BUỘC CHO AI CODING AGENT (ANTIGRAVITY / CURSOR)

## 1. CHÍNH SÁCH ĐÓNG BĂNG `Alpha v3.8-B`
- Nhánh `main`, thư mục `src/`, và tệp `config/v38b_freeze.lock` đang bị **KHÓA CỨNG** ở phiên bản chuẩn **`Alpha v3.8-B`**.
- Tuyệt đối không tự ý chỉnh sửa tham số chiến lược, quản trị rủi ro, hay bộ khớp lệnh trên nhánh `main`.

## 2. QUY TẮC THỬ NGHIỆM (SANDBOX WORKFLOW)
- Khi người dùng yêu cầu sửa, tối ưu hoặc test tính năng mới, Agent **BẮT BUỘC** phải tạo nhánh Git mới:
  ```bash
  git checkout -b exp/<tên-thử-nghiệm>
  ```
  trước khi sửa bất kỳ dòng code nào. Tuyệt đối không bao giờ sửa trực tiếp trên nhánh `main`.
- Mọi kịch bản backtest/nghiên cứu thử nghiệm mới phải đặt trong thư mục `experiments/`.

## 3. QUY TẮC HỢP NHẤT (MERGE GATE)
- Agent tuyệt đối **KHÔNG** được merge nhánh `exp/*` vào `main` hoặc cập nhật lại `config/v38b_freeze.lock` nếu chưa nhận được câu lệnh xác nhận trực tiếp từ người dùng với cụm từ chính xác:
  > `"XÁC NHẬN NÂNG CẤP CODE CHÍNH"`

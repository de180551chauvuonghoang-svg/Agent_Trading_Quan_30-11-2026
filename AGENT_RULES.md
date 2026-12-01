# AGENT_RULES.md — Chính Sách Đóng Băng Mã Nguồn `Alpha v3.8-B`

1. **CHÍNH SÁCH ĐÓNG BĂNG `Alpha v3.8-B`:** Nhánh `main`, thư mục `src/`, và tệp `config/v38b_freeze.lock` đang bị **KHÓA CỨNG** ở phiên bản chuẩn `Alpha v3.8-B`.
2. **QUY TẮC THỬ NGHIỆM:** Khi người dùng yêu cầu sửa, tối ưu hoặc test tính năng mới, Agent **BẮT BUỘC** phải tạo nhánh Git mới (`git checkout -b exp/<tên-thử-nghiệm>`) trước khi sửa bất kỳ dòng code nào, không bao giờ sửa trực tiếp trên nhánh `main`. Các thử nghiệm mới phải đặt trong `experiments/`.
3. **QUY TẮC HỢP NHẤT (MERGE GATE):** Agent tuyệt đối không được merge nhánh `exp/*` vào `main` hoặc cập nhật lại `config/v38b_freeze.lock` nếu chưa nhận được câu lệnh xác nhận trực tiếp từ người dùng với cụm từ: `"XÁC NHẬN NÂNG CẤP CODE CHÍNH"`.

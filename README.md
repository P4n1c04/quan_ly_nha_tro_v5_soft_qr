# Quản Lý Nhà Trọ v5.1

> **Sửa lỗi khởi động của v5:** `MO_UNG_DUNG.bat` không còn thoát im lặng. Nếu có lỗi Python, launcher sẽ hiện thông báo và ghi `error_log.txt`.

Ứng dụng desktop Python + SQLite dành cho quản lý nhiều khu/dãy trọ, ưu tiên người ít rành máy tính.

## Giao diện mới

- Sidebar sáng, ít tương phản gắt hơn và dễ đọc.
- Dashboard dạng card mềm, khoảng cách thoáng và màu trạng thái rõ ràng.
- 4 thao tác chính vẫn ở đầu trang: Thêm phòng, Thêm người thuê, Tính tiền tháng, In/Thu hóa đơn.
- Hiệu ứng nhẹ: fade khi mở app, hover card mềm, số liệu đếm lên và thanh tỷ lệ phòng chạy mượt.
- Không dùng animation nặng nên vẫn phù hợp máy cấu hình bình thường.
- Các khu trọ có chip trạng thái: CÒN PHÒNG / ĐÃ KÍN / BẢO TRÌ.

## VietQR trên hóa đơn PDF

Bản này hỗ trợ VietQR Quick Link. Sau khi nhập tài khoản nhận tiền ở **Cài đặt / QR**:

1. Chọn ngân hàng.
2. Nhập số tài khoản và tên chủ tài khoản.
3. Bật **QR** rồi lưu.
4. Khi xuất hóa đơn PDF, app tự tạo QR với:
   - đúng số tiền của hóa đơn;
   - nội dung chuyển khoản gồm tiền trọ + số phòng + tháng;
   - thông tin ngân hàng và số tài khoản.

Nếu lúc xuất PDF không có Internet, PDF vẫn được tạo và vẫn hiển thị thông tin chuyển khoản, chỉ có ảnh QR có thể không tải được.

> QR dùng Quick Link công khai của VietQR. Không cần API key cho cách này. Chức năng này chỉ tạo mã chuyển khoản, không tự xác nhận khách đã thanh toán.

## Cách chạy trên Windows

1. Cài Python 3 nếu máy chưa có. Khi cài nhớ chọn **Add Python to PATH**.
2. Giải nén thư mục.
3. Bấm đúp **`MO_UNG_DUNG.bat`**.
4. Lần đầu cần Internet để tự cài `customtkinter` và `reportlab`.

## Test bằng dữ liệu mẫu

- Dữ liệu thật: `MO_UNG_DUNG.bat`
- Dữ liệu mẫu: `CHAY_DU_LIEU_MAU.bat`
- Database mẫu: `nhatro_sample.db`

DB mẫu có 3 dãy, 12 phòng, phòng trống/đang thuê/bảo trì, khách thuê, tạm trú, điện nước, chi phí, phát sinh và hóa đơn đã thu/chưa thu.

Thông tin ngân hàng trong DB mẫu để trống để tránh vô tình tạo mã thanh toán tới một tài khoản thật. Bạn chỉ cần vào **Cài đặt / QR** và nhập tài khoản của mình để test.

## Chức năng chính

- nhiều khu/dãy trọ;
- thêm/sửa/xóa phòng và người thuê;
- tạm trú/tạm vắng;
- điện, nước, tiền nhà;
- thêm/sửa/xóa phí định kỳ;
- khoản phát sinh theo tháng;
- lịch sử hóa đơn;
- đã thu/chưa thu;
- PDF hóa đơn tiếng Việt + VietQR;
- CSV lịch sử;
- sao lưu SQLite.
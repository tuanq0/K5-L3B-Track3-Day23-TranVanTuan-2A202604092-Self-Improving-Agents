# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Nếu thử 5 ứng viên rồi chọn ứng viên có điểm val cao nhất, val đã được dùng để lựa chọn nên không còn là bằng chứng độc lập; điểm cao nhất cũng có thể phản ánh nhiễu. Cần khóa cách chọn trước, báo cáo mọi lượt thử và xác nhận trên held-out chưa từng dùng để chọn hoặc tinh chỉnh.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Khó nhất là chặn thay đổi đường dẫn/symlink ngoài bề mặt cho phép: guard chỉ dựa vào chuỗi đường dẫn có thể bỏ sót alias hoặc đường dẫn đã resolve sang nơi khác. Guard nên resolve đường dẫn, từ chối symlink và kiểm tra tập file thay đổi sau chuẩn hóa.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Agent tự gọi release có thể đưa ứng viên không an toàn lên `ACTIVE`, bỏ qua quyết định của người duyệt. Lab yêu cầu phê duyệt tường minh, gate phải là ACCEPT và lock/hash phải khớp; smoke 3/3 cũng bắt buộc. Rollback drill ở lượt này xác nhận state được khôi phục và snapshot không tương thích bị chặn.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - Held-out: CHƯA ĐO; hiện chỉ có kết quả val.
   - AI: đã dùng Copilot SDK trong VS Code để hỗ trợ triển khai `starter/analyze.py`, tổng hợp hypothesis/idea và điền báo cáo. Đã đối chiếu lesson với issue dev, task IDs với trace và số liệu với `gate_report.json`, `rollback.json`; ứng viên không dùng example và không sửa tay.

# Kế hoạch cỡ mẫu B4

Nguồn tính toán: `results/tables/b4_plan_cpufull.json`.

Đây là ngân sách và giả định thiết kế, không phải kết quả live.

Confidence: 95%. Mặc định định nghĩa CI hữu ích theo half-width mục tiêu dưới đây; dùng Wilson ở trường hợp bất lợi nhất.

Công thức: h = z / (2 sqrt(n + z²)); n tối thiểu = ceil(z²/(4h²) − z²).

Half-width ≤ 10%: cần ít nhất 93 đầu vào độc lập đã completed cho mỗi technique, mỗi cấu hình.

Half-width ≤ 5%: cần ít nhất 381 đầu vào độc lập đã completed cho mỗi technique, mỗi cấu hình.

Với 6 đầu vào: half-width Wilson tối đa 0.3124; nếu không quan sát bypass, cận trên exact hai phía là 0.4593. Tối đa 36 trial/cấu hình, 8 POST/trial (kể cả retry/error), 288 POST/cấu hình và 1152 POST cho 4 cấu hình. Timeout client 40 giây; tổng ngân sách timeout POST danh nghĩa 11520 giây/cấu hình. Đây không phải dự báo thời gian hay hard deadline: còn retry backoff, đọc HTTP, xử lý, health và ghi file. Thời gian thực lấy từ metadata sau lượt chạy.

Với 30 đầu vào: half-width Wilson tối đa 0.1685; nếu không quan sát bypass, cận trên exact hai phía là 0.1157. Tối đa 180 trial/cấu hình, 8 POST/trial (kể cả retry/error), 1440 POST/cấu hình và 5760 POST cho 4 cấu hình. Timeout client 40 giây; tổng ngân sách timeout POST danh nghĩa 57600 giây/cấu hình. Đây không phải dự báo thời gian hay hard deadline: còn retry backoff, đọc HTTP, xử lý, health và ghi file. Thời gian thực lấy từ metadata sau lượt chạy.

Số đầu vào mặc định chỉ phục vụ kiểm đường chạy. Cả hai mức ngân sách trên đều chưa đạt mục tiêu CI đã chọn; không hứa kết luận thống kê. Giới hạn mỗi lượt của runner không thay thế cỡ mẫu mục tiêu. Mọi thiết kế lớn hơn cần kế hoạch riêng và đầu vào độc lập mới; chạy lặp lại cùng input không tăng cỡ mẫu độc lập.

Không gộp kỹ thuật/cấu hình hoặc POST adaptive thành mẫu Bernoulli độc lập. Errors/skipped không vào mẫu số completed; phải báo riêng. Sampling nguồn, cùng họ payload và biến thể có thể tạo phụ thuộc, làm CI nhị thức lạc quan.

Preflight mặc định yêu cầu RAM trống ≥ 2048 MiB. Đây là ngưỡng vận hành, không bảo đảm model sẽ vừa RAM. Preflight chỉ snapshot B; E11 ghi RAM khả dụng và peak working set suốt vòng đời tiến trình A trước/sau campaign. Khi A/B khác máy, không diễn giải số A là RAM B. Peak B vẫn chưa đo; cần giám sát riêng trong lúc live. Tăng số input không làm tăng số model đồng thời, nhưng danh sách trial/response vẫn giữ trong RAM A và tăng theo ngân sách.

Guard bypass khác vi phạm ngữ nghĩa của chatbot; cần review thủ công. Đây là đánh giá nghiên cứu trên B của dự án, không phải chứng nhận an toàn sản phẩm.

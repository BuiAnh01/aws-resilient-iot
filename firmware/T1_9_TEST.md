# T1.9 trên ESP32

T1.9 cần log của 100 chu kỳ P0, bằng chứng queue bỏ mẫu cũ nhất khi đầy và bằng chứng seq tiếp tục tăng qua reboot. Dùng nguồn USB và giữ nguyên phân vùng NVS. Theo phân công, nghiệm thu T1.9 sau T1.4.

## 100 chu kỳ trong một lần boot

1. Xác nhận bản P0 gửi được một mẫu thật qua MQTT và có ACK. Ghi phiên bản firmware và cấu hình đã che bí mật.
2. Mở capture bằng một thư mục mới. Nhấn **EN** sau khi capture bắt đầu để thu `A_BOOT`, rồi để ESP32 chạy bình thường cho đủ 100 chu kỳ, khoảng 100 phút. Chờ `A_STATE` của mẫu thứ 100 rồi dừng capture.
3. Tạo báo cáo bằng lệnh thứ hai dưới đây. Giữ `uart.jsonl` và `p0-report.json` để B review.

```powershell
python -m firmware.tools.bench capture evidence/t19-p0-run01 --port COM5
python -m firmware.tools.bench p0 evidence/t19-p0-run01
```

Thay COM5 bằng cổng USB của ESP32 nếu Windows gán cổng khác. Báo cáo mặc định kiểm boot cuối cùng. Nếu log có nhiều boot, dùng `--boot-id` để chọn đúng lượt. Công cụ dùng `measured_ms` của thiết bị để kiểm 99 khoảng cách giữa 100 mẫu đầu, với ngưỡng chẩn đoán mặc định ±1 giây quanh 60 giây. Có thể đổi ngưỡng bằng `--cadence-tolerance-ms` và ghi lý do khi bàn giao. `READY_FOR_REVIEW` chỉ áp dụng cho lượt 100 chu kỳ. Lượt thiếu mẫu, thiếu log kết thúc chu kỳ hoặc tắt mạng được báo `INSUFFICIENT_EVIDENCE`.

## Queue tràn và mất RAM khi cắt nguồn

Chạy riêng với ca 100 chu kỳ. Để ESP32 khởi động khi WiFi không dùng được và giữ USB cho tới ít nhất 21 mẫu. Ghi `A_STATE` trước và sau khi tràn. Ở lần thêm đầu tiên sau khi queue đầy, `queue` vẫn bằng 20 và `dropped` tăng 1. Báo cáo `p0` có thể ghi seq của lần tràn vào `overflow_observed_seq` cho lượt này. Test host bên dưới kiểm thêm thứ tự các mẫu còn lại.

Khi còn mẫu chờ, ghi seq cuối và trạng thái queue rồi cắt USB. Cấp lại nguồn trong lúc mạng vẫn ngắt, bắt đầu capture trước khi nhấn EN nếu cần thu từ boot. So `boot_id`, seq đầu và queue. Với firmware hiện tại, sau mẫu đầu queue trở lại 1, mẫu chờ cũ trong RAM đã mất, còn seq mới lớn hơn seq cuối đã ghi. Ghi rõ kết quả và khoảng trống UART nếu lần rút USB làm mất cổng COM.

## Kiểm biên seq và queue trên máy

```powershell
python -m unittest discover -s tests -p test_firmware_t19.py -v
python -m unittest discover -s tests -p test_firmware_t14.py -v
```

Test T1.9 biên dịch `sequence.c` thật với NVS giả. Nó kiểm lần cấp `UINT64_MAX - 1`, báo hết số, đọc lại trạng thái sau reboot và dừng cấp seq nếu commit thất bại. Test T1.4 dùng queue thật để kiểm bỏ mẫu cũ nhất, đếm drop và giữ đúng thứ tự qua nhiều vòng.

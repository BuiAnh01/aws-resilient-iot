# Firmware ESP32 — PlatformIO + ESP-IDF

A phụ trách sensor, seq, queue, encoder và delivery; transport nhận từ nhánh B/Test được tích hợp tại `firmware/transport.c/.h`.

- Môi trường `p0`: espressif32@8.0.0, ESP-IDF 6.1.0, ESP-MQTT 1.1.0 (manifest và dependencies.lock).
- ESP32 DOIT DevKit V1; SHT40 qua I2C SDA21/SCL22, nguồn 3V3, GND chung, pull-up ngoài theo mạch nhóm.
- Đọc một mẫu/60s, seq lưu riêng trong seq_nvs, RAM queue 20 mẫu, batch tối đa 6, QoS1 và ACK đúng session/packet.
- Kiểu sample_t dùng chung từ contracts/telemetry.h, lưu milli-unit. Encoder tạo payload đúng schema của B.
- Mặc định build không cần mạng hay secret. Config riêng theo firmware/network.example.json đặt tại .local/firmware-network.json ở root repo.
- Build chuẩn từ root: `pio run -d firmware -e p0`. Core đã kiểm trên máy học: 6.2.0.

Hướng dẫn đầy đủ, lệnh Windows, test local và ca kiểm trên bo: [T1_4_TEST.md](T1_4_TEST.md).

Xem [quy trình thu UART và lập báo cáo T1.5/T1.6](T1_5_T1_6_TEST.md) để chạy ca mất WiFi và ghi cửa sổ bàn thử.

Xem [hướng dẫn T1.9](T1_9_TEST.md) để kiểm 100 chu kỳ P0, queue tràn và seq qua reboot.

RAM queue mất khi cắt điện; seq NVS không làm mẫu trong RAM tồn tại qua reboot. Không tự erase/format khi lỗi state. Có PUBACK chưa đồng nghĩa lưu đủ hai kho. Các test local/build không thay cho nghiệm thu trên bo thật.

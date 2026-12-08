# Lệnh kiểm thử firmware và sequence RAM

## 1. Vào thư mục repo
```powershell
Set-Location 'C:\Users\ADMIN\Desktop\HCMUT\261\Cloud_Computing\BTL\aws-resilient-iot'
```

## 2. Build firmware

```powershell
& '..\.tools\pio-venv\Scripts\python.exe' -m platformio run -d firmware -e p0
```

Mong đợi: `[SUCCESS]`.

## 3. Nạp firmware lên ESP32

Thoát monitor bằng Ctrl+C trước khi nạp.

```powershell
& '..\.tools\pio-venv\Scripts\python.exe' -m platformio run -d firmware -e p0 -t upload --upload-port COM5
```

Mong đợi: `[SUCCESS]`.

## 4. Mở monitor

```powershell
& '..\.tools\pio-venv\Scripts\python.exe' -m platformio device monitor --port COM5 --baud 115200
```

Nhấn EN/RESET trên bo để quan sát từ đầu.
## T1.4: encoder, ACK/retry và mạng thật

Xem [T1_4_TEST.md](T1_4_TEST.md) để chạy test C trên host, cấu hình WiFi/cert và kiểm các ca trên ESP32.

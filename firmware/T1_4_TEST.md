# T1.4 — Cách chạy và kiểm chứng

Ngày triển khai: 17/11/2026. Phần code đã tích hợp nhánh `B/Test` commit `8a3c9e4`; phiên bản merge local là `faae712`. Các thay đổi T1.4 tiếp theo vẫn là working tree, chưa commit/push.

## 1. Luồng đang chạy

```text
app_main: mỗi 60 giây
  sequence_next → tạo sample mới → chụp giờ/trạng thái đồng bộ → sensor_read
  → chuyển sang milli-unit theo contracts/telemetry.h → queue_push (RAM 20)
  → delivery_flush (deadline chung 20 giây)
      → giữ batch cũ hoặc peek tối đa 6 mẫu cũ nhất
      → connect WiFi/NTP/MQTT-TLS qua worker
      → telemetry_encode → publish QoS1 → chờ ACK
      → chỉ khi session + packet_id khớp: queue_remove_acked theo seq
      → còn backlog: tiếp tục trong cùng deadline
  → xTaskDelayUntil đến chu kỳ tiếp theo
```

Mẫu READ_ERROR vẫn có seq. Trên wire, giá trị lỗi là null. Mẫu đo trước khi đồng bộ giờ giữ `clock_quality=UNSYNCED`, `sample_ts=null` khi gửi lại. `publish_ts` lấy mới theo lần gửi, không thuộc canonical sample.

Queue và delivery chỉ do app task sửa. Worker quản lý client, copy payload và chuyển ACK về event queue. Mỗi client mới có session mới, không tự reconnect client cũ. Giữ bản sao batch giúp retry không bị thay đổi nội dung khi RAM queue tiếp tục drop-oldest giữa các attempt.

Ngân sách 20 giây giới hạn thời gian app chờ cho cả đợt, không phải 20 giây cho từng API. Worker nhận yêu cầu hủy khi hết hạn; cleanup TLS và lịch FreeRTOS cần được đo trên board, không phải bảo đảm hard real-time.

## 2. Test tự động trên máy tính — không cần ESP32/AWS

Chạy từ root repo. Máy cần GCC trong PATH; Windows hiện tại đã có `C:\msys64\ucrt64\bin\gcc.exe`. Ubuntu CI dùng GCC có sẵn.

```powershell
# Môi trường .venv đã được tạo khi triển khai. Máy khác có thể tạo lại:
python -m venv .venv
& '.\.venv\Scripts\python.exe' -m pip install -r requirements-dev.txt

# Test C production: queue.c, telemetry.c, delivery.c; transport là fake.
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests -p test_firmware_t14.py -v

# Regression validator do B cung cấp.
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests -p test_validation.py -v
```

Mong đợi lần lượt `Ran 2 tests ... OK` và `Ran 11 tests ... OK`. Một test Python chạy harness C chứa nhiều ca assert; không đếm hai test Python là toàn bộ số tình huống logic đã kiểm.

Các ca trong harness:

| Ca | Kết quả bắt buộc |
| --- | --- |
| Một mẫu, ACK đúng | Xóa đúng mẫu, queue về 0 |
| ACK sai session hoặc sai packet | Không xóa; tiếp tục chờ ACK phù hợp |
| Mất ACK | Hết deadline 20s giả lập, giữ pending/queue |
| Retry sau timeout | Cùng seq/nội dung mẫu; session mới |
| Event đúng nhưng tại/sau deadline | Không xác nhận batch |
| Queue đã drop một phần batch | Chỉ xóa seq còn khớp, không ăn vào mẫu mới |
| ACK lặp | Không xóa thêm mẫu |
| Batch sai thứ tự | Từ chối, giữ nguyên queue |
| Ring quay nhiều vòng | Giữ đúng thứ tự cũ → mới |
| Backlog 20 mẫu | Batch 6,6,6,2 rồi queue rỗng |
| Queue thay đổi trong lúc gửi | Drop có đếm; mẫu mới vẫn được gửi tiếp |
| Connect dùng 19s rồi thiếu ACK | Tổng vẫn 20s, không cộng thêm một ngân sách khác |
| Buffer nhỏ / mẫu ngoài range | Encoder trả lỗi, không publish JSON dở dang |
| Seq UINT64_MAX, giờ/READ_ERROR xen kẽ | JSON của encoder thật được validator B chấp nhận |

Không chạy `unittest discover` tràn toàn bộ `tests`: file cũ `tests/test_mqtt_tls.py` của B là script live có thao tác kết nối ở mức import và còn placeholder. Hai lệnh trên chỉ chọn bộ test local cần dùng.

## 3. Build và xem cảm biến khi chưa có AWS

Không có `.local/firmware-network.json` thì pre-script sinh cấu hình `NETWORK_ENABLED=0`; firmware vẫn build và thu mẫu, nhưng không tạo ACK giả.

```powershell
& '..\.tools\pio-venv\Scripts\python.exe' -m platformio run -d firmware -e p0
& '..\.tools\pio-venv\Scripts\python.exe' -m platformio run -d firmware -e p0 -t upload --upload-port COM5
& '..\.tools\pio-venv\Scripts\python.exe' -m platformio device monitor --port COM5 --baud 115200
```

Hoặc PlatformIO → `p0 → General → Upload and Monitor`. Dừng monitor cũ trước khi upload. Không dùng erase-flash để xử lý lỗi: nó có thể xóa trạng thái seq.

Log cần thấy: cảnh báo `Network disabled`, `Queued seq=...`, `Delivery retained pending data`. Mỗi 60 giây seq thay đổi, queue tăng; đến mẫu 21 queue giữ 20 và dropped tăng 1. Đây là ca thu thập/queue, chưa chứng minh gửi mạng.

## 4. Cấu hình AWS thật

Cần B/C cung cấp endpoint, Thing/cert/key và IoT Policy cho thiết bị thật. Không tạo danh tính hoặc tài nguyên AWS tự động ở bước này.

```powershell
New-Item -ItemType Directory -Force '.local/certs' | Out-Null
Copy-Item 'firmware/network.example.json' '.local/firmware-network.json'
```

Chỉ copy lần đầu; không ghi đè config riêng đang dùng. Mở bản `.local/firmware-network.json` và sửa:

- `enabled`: true.
- `device_id`: danh tính đã provision, khớp MQTT client ID và inventory của B.
- `env`: dev/prod đúng quyền và inventory. Topic tự sinh `cc/{env}/{device_id}/telemetry`.
- `wifi_ssid`, `wifi_password`: WiFi 2.4 GHz của ESP32.
- `mqtt_endpoint`: hostname AWS IoT thật, không thêm `mqtts://` hay port.
- `root_ca`, `client_cert`, `private_key`: đường dẫn file PEM tính từ root repo; mặc định ở `.local/certs`.

Script kiểm cấu hình và sinh `firmware/.pio/network/network_config.h`, không in secret. Không có logic bỏ qua kiểm chứng certificate hay tự đồng bộ giờ bằng giá trị giả. SNTP cần truy cập mạng trước khi tạo TLS client.

**Private key được nhúng vào binary để ESP32 dùng mTLS.** Vì vậy cả `.local`, generated header và binary build bằng key thật đều là dữ liệu riêng; không đưa vào Git/evidence công khai. Repo đã ignore `.local/`, `.pio/` và file PEM/key. Cách này phù hợp bàn thử, chưa thay cho provisioning/secure storage trên sản phẩm thật.

Build lại bằng lệnh ở mục 3; pre-script sẽ đọc config mới. Config lỗi sẽ làm build dừng, không tự chuyển sang mạng giả.

## 5. Các ca kiểm trên board thật

Ghi UART log, commit/working tree, cấu hình đã che secret và thời gian thử vào `evidence/<run-id>/`. Kết quả mong đợi dưới đây chưa phải kết quả đã chạy.

### A. Gửi bình thường

1. Cấp USB, gắn SHT40: SDA21, SCL22, 3V3/GND và pull-up như mạch đã chốt.
2. Cho WiFi và NTP hoạt động; mở MQTT test client của AWS trên topic đúng.
3. Quan sát ít nhất ba chu kỳ.
4. Log phải có `Published session=... packet=...`, sau đó `ACK matched; count=1 queue=0` trong trạng thái không backlog.
5. Payload có seq dạng chuỗi; lần đo đầu có thể UNSYNCED/null vì đo trước khi NTP xong. Mẫu đó không được sửa thành giờ đồng bộ khi retry.
6. Các mẫu sau khi đồng bộ có sample_ts UTC. Khoảng đọc mục tiêu 60s, không phải 60s cộng thêm thời gian gửi.

### B. Lỗi cảm biến

Tắt nguồn trước khi đổi dây, tháo cảm biến rồi bật lại để kiểm lỗi an toàn. Chờ ba chu kỳ: có READ_ERROR và cảnh báo lỗi liên tiếp; nếu mạng sẵn sàng thì JSON có temperature_c/humidity_pct=null. Khôi phục cảm biến và kiểm log phục hồi. Không tạo giả giá trị 0 C / 0% để đánh dấu lỗi.

### C. Mất mạng và gửi bù

1. Bắt đầu khi queue đã rỗng, giữ USB.
2. Tắt AP hoặc chặn mạng của thiết bị trong 3–5 phút. Không cần chạy lại firmware để làm mất dữ liệu.
3. Quan sát queue tăng, pending giữ nguyên; log `Attempt elapsed_ms` không tăng thành 40/60s do cộng timeout riêng.
4. Bật lại mạng. Trong các lần flush tiếp theo phải có session mới sau lỗi, gửi pending cũ rồi các batch tối đa 6, queue trở về 0 khi đường truyền ổn định.
5. So payload theo seq: giá trị/sample_ts/clock_quality/status không đổi giữa các lần gửi; publish_ts có thể đổi.

Mốc 10 phút và đối chiếu hai kho đầy đủ là T1.5, không tự đánh dấu đạt chỉ từ ca 3–5 phút này.

### D. Queue đầy

Giữ thiết bị mất mạng trên 20 chu kỳ (hoặc dùng host test để kiểm nhanh). Queue dừng ở 20, dropped tăng theo mỗi lần bỏ mẫu cũ. Sau khi mạng lại, pending riêng vẫn có thể cứu được một mẫu đã bị loại khỏi queue. Vì vậy dropped là số bị loại khỏi queue, không phải trực tiếp số mất cuối cùng trên cloud.

### E. ACK sai/trễ và deadline

Dùng host harness để tiêm ACK sai/trễ có kiểm soát. MQTT test client thông thường không giúp giả PUBACK của broker. Không đổi code production để tự gọi xóa queue hoặc tạo ACK giả trên đường chạy thật.

Trên board đo `Attempt elapsed_ms` khi mạng/NTP/broker không tới được. Xác nhận app ngừng chờ trong ngân sách 20s, với sai số lịch RTOS đã đo và ghi lại; theo dõi worker cleanup/không lặp publish ngoài attempt. Nếu vượt ngân sách đáng kể thì giữ trạng thái FAIL để debug, không tuyên bố đạt chỉ vì host fake clock qua test.

## 6. Mức hoàn thành

- Implementation T1.4 và kiểm local: đã làm; xem log chạy cuối trong PROBLEMS cá nhân khi có.
- Hai chế độ build: mặc định network-disabled và enabled với fixture giả; không dùng fixture để upload lên board.
- Ca ESP32/WiFi/NTP/TLS/PUBACK thật: người học cần thực hiện với cấu hình thật và lưu log.
- PUBACK chỉ xác nhận lớp MQTT. Chưa chứng minh DynamoDB/S3 đã lưu đủ; đối chiếu cuối cần pipeline/evidence tương ứng.

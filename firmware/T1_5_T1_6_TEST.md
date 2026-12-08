# Thu bằng chứng T1.5 và T1.6

Cả hai ca dùng cùng firmware P0 và công cụ thu UART. Firmware in một dòng `A_SAMPLE` khi vừa tạo mẫu, `A_STATE` sau mỗi đợt gửi và `A_BOOT` khi khởi động. Máy tính đóng dấu giờ UTC lúc nhận dòng UART. Cửa sổ thử lấy theo giờ máy tính, nên mẫu `UNSYNCED` vẫn được ghi nhận nếu đúng schema.

## Chuẩn bị một lượt

1. Dùng cấu hình thật theo [hướng dẫn T1.4](T1_4_TEST.md). Trước T1.5, xác nhận T1.4 chạy trên board, B đã kiểm T3.3 và T5.2, và một mẫu thử truy được tới cả DynamoDB lẫn S3. Trước lượt nghiệm thu T1.6, cần bản cố định theo T6.1.
2. Build/nạp bản định chạy. Ghi commit, cấu hình đã che mật khẩu và SHA-256 của ELF đúng lượt build đó. Sau khi nạp, mở terminal từ thư mục gốc repo. Nếu trước đó dùng PlatformIO Monitor, thoát để giải phóng cổng UART.

```powershell
& '.\.venv\Scripts\python.exe' -m pip install -r requirements-dev.txt
& '.\.venv\Scripts\python.exe' -m serial.tools.list_ports -v
(Get-FileHash 'firmware/.pio/build/p0/firmware.elf').Hash.ToLowerInvariant()
git rev-parse HEAD
```

Tạo thư mục riêng bằng một mã lượt mới, ví dụ `evidence/t15-20261123-01`. Chọn cổng USB thật từ danh sách. `COM5` dưới đây chỉ là ví dụ.

```powershell
$run = 'evidence/t15-20261123-01'
& '.\.venv\Scripts\python.exe' -m firmware.tools.bench capture $run --port COM5
```

Giữ cửa sổ capture mở. Nhấn EN trên board **trước** khi bắt đầu ca để log có `A_BOOT`. So dấu vân tay trong log với hash ELF đã lưu. Với T1.5, giữ nguồn USB liên tục kể từ mốc bắt đầu. Chờ `A_STATE` báo `ok:true`, `queue:0`, `pending:0` trước khi đánh dấu và ngắt mạng. Chạy lệnh đánh dấu trong terminal thứ hai, dùng cùng giá trị `$run`.

Tạo `run.json` trong thư mục lượt. Điền giá trị thực vào các mục dưới đây. Ghi tag hoặc commit đã được chốt theo T6.1 tại `candidate_ref` cho T1.6. Đặt `prerequisites_confirmed` thành `true` sau khi B xác nhận các đầu vào T1.5.

```json
{
  "task": "T1.5",
  "run_id": "t15-20261123-01",
  "env": "dev",
  "device_id": "<device ID thực>",
  "firmware_revision": "<commit firmware>",
  "elf_sha256": "<SHA-256 của firmware.elf>",
  "config_label": "<nhãn cấu hình đã che bí mật>",
  "candidate_ref": null,
  "prerequisites_confirmed": false
}
```

Nếu firmware build từ working tree đang sửa, ghi rõ trạng thái đó trong phần mô tả lượt và giữ diff tương ứng. Dùng commit/tag cố định cho lượt nghiệm thu. Giữ UART và file đầu vào để B hoặc C có thể chạy lại báo cáo.

## T1.5 — Mất WiFi 10 phút

1. Đánh dấu `start`. Sau trạng thái queue rỗng, ngắt riêng WiFi của ESP32 và đánh dấu `wifi_off` ngay. Giữ USB và cloud hoạt động. Dùng đồng hồ đếm đủ 600 giây kể từ mốc vừa ghi.
2. Bật WiFi và đánh dấu `wifi_on`. Khi UART báo MQTT kết nối lại, đánh dấu `wifi_recovered`. Nếu hết thời gian chờ mà chưa nối lại, giữ log và bỏ mốc phục hồi.
3. Khi gửi bù xong, kiểm dòng `A_STATE` có `queue:0` và `pending:0`, rồi đánh dấu `end`. Nếu ca thất bại, vẫn đánh dấu `end` và lưu hiện trạng. Đợi ít nhất một dòng UART sau `end`, sau đó dừng capture bằng Ctrl+C.

Các lệnh dưới đây chạy tại thời điểm quan sát từng mốc.

```powershell
$run = 'evidence/t15-20261123-01'
$py = '.\.venv\Scripts\python.exe'
& $py -m firmware.tools.bench mark $run start
& $py -m firmware.tools.bench mark $run wifi_off
# Chờ đủ 600 giây rồi bật lại WiFi.
& $py -m firmware.tools.bench mark $run wifi_on
# Chờ UART báo MQTT kết nối lại.
& $py -m firmware.tools.bench mark $run wifi_recovered
# Chờ A_STATE xác nhận đã gửi hết.
& $py -m firmware.tools.bench mark $run end
& $py -m firmware.tools.bench report $run
```

Lệnh `report` sinh `source.jsonl` và `manifest.json`. Gửi ledger cho B qua kênh nhóm để B xác định đúng `env`, `device_id` và tập `seq` cần truy. Mã lượt ở laptop là mã bằng chứng, còn `run_id` trong AWS có thể lấy từ inventory của B.

### Dữ liệu cần từ B sau khi cloud xử lý xong

Đặt hai file JSONL trong thư mục lượt. Mỗi dòng là một object.

| File | Các trường công cụ đọc |
| --- | --- |
| `dynamodb.jsonl` | `env`, `device_id`, `seq` dạng chuỗi thập phân, `sample_hash`, `complete` dạng boolean. Dùng khóa `pk` hiện hành `env#device_id` để truy. |
| `s3.jsonl` | Mỗi dòng là một object raw S3 thực của lượt. Dùng `raw_key` từ DynamoDB hoặc prefix thực do B xác nhận để tìm object. Giữ `env`, `device_id`, `sample_hash` và object `sample` nguyên gốc. |

Nếu tìm đủ phạm vi truy mà một kho thiếu mẫu, giữ kết quả truy đó. Dòng vắng mặt sẽ xuất hiện trong `missing_seq`. Với DynamoDB, bản ghi `complete:false` chưa vào tập F. Với S3, công cụ tính lại hash từ `sample` rồi mới đối chiếu hash đã lưu.

Khi B xác nhận cloud đã drain và đã xuất đủ phạm vi, đánh dấu `cloud_drained`. Chỉ dùng `--source-complete` sau khi kiểm UART thu liên tục qua cả hai đầu cửa sổ và không mất dữ liệu. Nếu còn nghi ngờ, chạy lại lệnh không có cờ để báo thiếu bằng chứng.

```powershell
& $py -m firmware.tools.bench mark $run cloud_drained
& $py -m firmware.tools.bench report $run --source-complete
```

`manifest.json` có số lượng G/F, danh sách thiếu/xung đột/thừa, thời gian mất WiFi và thời gian tới lúc MQTT nối lại. `PASS` yêu cầu đầu vào, điều kiện ca thử và đối chiếu đều đạt. `INSUFFICIENT_EVIDENCE` giữ nguyên các quan sát hiện có và để `loss_pct` trống nếu chưa đủ G/F. B review log và số liệu trước khi nghiệm thu.

## T1.6 — Cửa sổ bàn thử thật

Dùng thư mục mới và đặt `task` thành `T1.6`. Sau khi có bản P0 cố định, ghi `candidate_ref` và hash ELF. Dùng cùng cách capture, đánh dấu `start` và `end` cho đoạn chạy bình thường. Có thể lấy một cửa sổ khoảng 100 phút từ lượt T1.9 nếu đúng phiên bản và lưu đủ bằng chứng. Cho ca ngắt WiFi có chủ đích một thư mục khác. Nếu phát sinh gián đoạn tự nhiên, đánh dấu `down` khi phát hiện và `up` khi quan sát đã phục hồi. Viết rõ tiêu chí nhận diện downtime trong ghi chú lượt.

Manifest ghi thời điểm bắt đầu/kết thúc, thời lượng, phiên bản, các khoảng gián đoạn đã đánh dấu và độ phủ theo ô 60 giây. Công cụ tính coverage bằng số ô trọn vẹn có mẫu nguồn chia cho số ô trọn vẹn trong cửa sổ, tách phần giây lẻ cuối lượt. Đây là độ phủ của quan sát mẫu. Nếu thiếu marker gián đoạn, số giây downtime ghi nhận có thể thấp hơn thực tế. Dùng danh sách đợt gửi lỗi và ô trống trong manifest để rà lại log.

Nếu có export hai kho cho T1.6, áp dụng cùng cách đối chiếu trên cửa sổ này. Chỉ báo loss khi ledger nguồn đầy đủ, đã drain và có kết quả truy hai kho. Kết quả `READY_FOR_REVIEW` cho biết manifest đủ phần để đưa B xem. C có thể dùng dữ liệu lượt chạy cho T6.4.

## Kiểm local

```powershell
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests -p test_bench_evidence.py -v
```

Bộ test tạo fixture UART và hai kho trong thư mục tạm để kiểm cách tính. Bằng chứng nghiệm thu lấy từ lượt ESP32 và AWS thật.

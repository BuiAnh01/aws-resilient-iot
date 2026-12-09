# Simulator · T4.1–T4.3

Simulator phát dữ liệu ảo theo schema chung với firmware. A quản lý danh sách thiết bị, runner và ledger mẫu nguồn. B provision danh tính, duyệt inventory dev và xác nhận dữ liệu qua hai kho. C xác nhận account, hạ tầng dev, quota và ngân sách với A/B.

## Chạy thử trên máy

Chạy trong thư mục gốc của repo bằng PowerShell. Ví dụ dùng venv hiện có của dự án.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements-dev.txt
& $py -m unittest discover -s tests -p test_simulator.py -v

$base = '.local/simulator'
$cohort = 'local-' + (Get-Date -Format 'yyyyMMddHHmmss')
& $py -m simulator.runner plan $cohort --count 10 --output "$base/$cohort.json"
& $py -m simulator.runner run --inventory "$base/$cohort.json" --seed 3141 --output "$base/$cohort-run01"
```

Lượt offline mô phỏng CONNACK, PUBACK và thời gian. Với 10 nguồn, kết quả mong đợi là 50 dòng trong `generated.jsonl` và 5 mốc có 10 ACK mô phỏng mỗi mốc. Đổi `--count 100` và dùng tên cohort mới để kiểm 500 mẫu. Lượt sau cùng cohort, checkpoint và seed dùng mẫu nhiệt độ/độ ẩm tái lập và cấp `seq` tiếp theo.

## T4.1 · Danh tính, inventory và checkpoint

1. A tạo một inventory bằng `plan` với tên cohort đã thống nhất và 10 hoặc 100 nguồn. Có thể dùng 10 tên đầu của cohort 100 cho lượt nhỏ nếu B gửi bằng đúng bản ghi đã duyệt của các thiết bị đó. Dùng lại các danh tính đã provision cho các lượt lặp cùng mức.
2. B đối chiếu danh sách với inventory hiện hữu. Trong đúng dev account/region, B tạo một Thing và một certificate riêng cho mỗi tên, gắn cert với Thing và policy dev đã duyệt. Giữ `device_id = client_id = thing_name` và chỉ cấp quyền publish vào `cc/dev/<device_id>/telemetry`. B ghép các mục mới với inventory dev đã có và triển khai inventory đó cho consumer. Giữ mục `source: real` của ESP32. Dùng một cây thư mục riêng cho cert simulator. [AWS IoT thing policy variables](https://docs.aws.amazon.com/iot/latest/developerguide/thing-policy-variables.html)
3. B gửi A inventory đầy đủ đã triển khai, danh sách certificate ID và mốc `first_seq` của từng thiết bị. Giá trị `"0"` dành cho danh tính mới. Nếu đã dùng, dùng chung checkpoint cũ hoặc xác nhận số đầu tiếp theo với B trước khi khởi tạo lại. Runner xác minh cert ID theo SHA-256 của cert, bác bỏ cert dùng chung trong cohort và kiểm tra cặp cert/key qua TLS context. Runner ghi SQLite trước khi giao số và dùng checkpoint chung cho các lượt dev do một máy phát quản lý.
4. Sau khi C lưu bằng chứng T4.4 và xác nhận drain, B đối chiếu danh sách tên Thing, cert ID và liên kết đã tạo riêng cho cohort. Gỡ policy và Thing principal, vô hiệu hóa và xóa cert, rồi xóa đúng Thing thuộc danh sách đó. Giữ policy dùng chung và các danh tính đã có trước. Cập nhật bản inventory triển khai với B sau khi dọn. [AWS IoT certificate deactivation](https://docs.aws.amazon.com/iot/latest/developerguide/activate-or-deactivate-device-cert.html)

Dùng `.local/simulator/private-dev/` cho các tệp riêng. Ví dụ cấu trúc cho một thiết bị

```text
.local/simulator/private-dev/
  root-ca.pem
  provisioned.json
  sim-load-001/
    device-cert.pem
    private-key.pem
```

Định dạng `provisioned.json` dưới đây dùng giá trị minh họa. Certificate ID thật phải là fingerprint SHA-256 dạng hex thường, gồm 64 ký tự.

```json
{
  "account_id": "123456789012",
  "region": "ap-southeast-2",
  "devices": {
    "sim-load-001": {
      "certificate_id": "REPLACE_WITH_CERTIFICATE_ID",
      "first_seq": "0"
    }
  }
}
```

Giữ private key, bundle provisioning và checkpoint ngoài Git, CI và Terraform state.

### Provision theo danh sách trên nhánh Terraform của C

Chạy từ root repo của bản ghép có code simulator và nhánh `C/terraform`. C dùng một checkout để cấp cert và chạy Terraform. Script dùng `boto3` từ `requirements-dev.txt`. Chế độ cấp cert cần OpenSSL trên PATH, thông tin xác thực IAM và Amazon Root CA phù hợp tại `.local/simulator/private-dev/root-ca.pem`.

Tạo trước inventory ghép và layer ZIP trên máy. Lệnh mặc định chỉ xử lý file cục bộ.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m scripts.provision_sim --base-inventory infra/inventory.json --cohort simulator/inventories/cohort-100.json
```

Kết quả nằm trong `.local/simulator/provisioning/`. `inventory-dev.json` giữ nguyên các mục đã có và thêm nhóm 100. `inventory-layer.zip` chứa chính JSON đó ở root ZIP. B và C review danh sách trước khi dùng. Nhóm 10 là tập con nên dùng lại 10 bộ cert đầu.

Khi B/C xác nhận account dev, nhóm ID mới và `first_seq=0` cho các mục chưa có hồ sơ, C hoặc người được giao chạy:

```powershell
$account = '<ID tai khoan dev gom 12 chu so>'
& $py -m scripts.provision_sim --base-inventory infra/inventory.json --cohort simulator/inventories/cohort-100.json --account-id $account --issue-certificates --confirm-new-sequences
```

Thêm `--profile <ten-profile-aws>` nếu dùng profile đặt tên. Script kiểm account qua STS, cố định region ở Sydney, tạo key cục bộ và gửi CSR cho AWS IoT Core. Mỗi thiết bị có một bộ tại `.local/simulator/private-dev/<device_id>/`. Terraform nhận bản sao **certificate công khai** tại `.local/certs/<device_id>/device_cert.crt`. Hồ sơ đã có giữ nguyên certificate và `first_seq`. Nếu còn `issue.pending` và chưa có cert cục bộ, kiểm tra kết quả trên AWS và khôi phục cert tương ứng trước khi chạy tiếp. Một CSR lặp lại có thể tạo thêm cert. [AWS IoT CreateCertificateFromCsr](https://docs.aws.amazon.com/iot/latest/apireference/API_CreateCertificateFromCsr.html)

Trên checkout Terraform, C xem và áp dụng patch sau một lần. Patch phù hợp với nhánh `C/terraform` tại commit `a4167cb`. Nếu nhánh đã khác, đối chiếu nội dung patch trước khi tích hợp.

```powershell
git apply --check scripts/terraform-simulator-inventory.patch
git apply scripts/terraform-simulator-inventory.patch
terraform -chdir=infra fmt
terraform -chdir=infra workspace select dev
terraform -chdir=infra validate
terraform -chdir=infra plan -var="simulator_inventory_dir=../.local/simulator/provisioning" -out=dev-sim.tfplan
terraform -chdir=infra show dev-sim.tfplan
```

C kiểm tra đúng workspace, account, Lambda layer và các Thing/policy/link dự kiến. Cũng kiểm tra plan giữ tài nguyên hiện hữu, nhất là Thing của ESP32, `sim-001` và mapping SQS. Sau khi nhóm duyệt plan, C dùng `terraform -chdir=infra apply dev-sim.tfplan`. Patch đưa inventory vào `/opt/inventory.json` của Lambda dev và dùng cùng JSON để chọn Thing trong Terraform. Giữ lại biến `simulator_inventory_dir` trong các lần plan/apply dev khi vẫn sử dụng layer. [Cách AWS Lambda gắn layer](https://docs.aws.amazon.com/lambda/latest/dg/adding-layers.html)

Runner dùng `--approved-inventory .local/simulator/provisioning/inventory-dev.json` sau khi deploy. Lượt đầu kiểm 10 nguồn trước khi lên 100. Hai lượt này có kế hoạch 550 lần publish nếu đủ slot. Nghiệm thu sáu lượt dùng kế hoạch 1.650 lần publish. C đối chiếu chi phí thực với thời gian kết nối, actions của rule, request downstream, retry, lưu trữ và log. [Giá AWS IoT Core](https://aws.amazon.com/iot-core/pricing/)

## T4.2 · Giới hạn chạy trên AWS dev

Mẫu cấu hình dùng 10 CONNECT/s, 10 PUBLISH/s, tối đa 20 thao tác đang xử lý đồng thời và 100 client. Ở mức 100, mỗi pha có dự toán 10 giây cấp lượt cộng 5 nhóm × 3 giây timeout, tổng 25 giây. Runner chừa thời gian kết nối lại trong từng mốc 60 giây và giới hạn khoảng cách giữa hai CONNECT của cùng client ID.

| Cần xác nhận trước lượt live | Nơi kiểm tra |
| --- | --- |
| Account, region, endpoint ATS | B/C xác nhận dev account và IoT Core Settings. |
| CONNECT/s, PUBLISH inbound/outbound/s, client đồng thời, rule evaluations/s | B/C đọc giá trị áp dụng trong Service Quotas, trừ tải nền và giữ dư địa cho rule và subscriber. |
| Throttle ở IoT Core/SQS/Lambda/DynamoDB | B/C thống nhất ngưỡng dừng, xem lỗi/throttle, queue age và backlog trong CloudWatch. Dừng runner khi vượt ngưỡng đã duyệt. |
| Máy chạy tải | A ghi cấu hình máy, CPU, RAM đỉnh, throughput, ACK và mức kết nối thực đo. So với giới hạn cấu hình sau lượt kiểm tra được duyệt. |
| Chi phí | C kiểm tra giá theo region, tải nền, điều kiện credit và Budget. Lưu dự toán trước credit và liên kết bằng chứng. |

[AWS IoT Core quotas](https://docs.aws.amazon.com/general/latest/gr/iot-core.html) · [Xem quota áp dụng theo account](https://docs.aws.amazon.com/servicequotas/latest/userguide/gs-request-quota.html) · [Giá AWS IoT Core](https://aws.amazon.com/iot-core/pricing/)

Cận theo lịch cho một lượt 100 nguồn gồm 500 CONNECT, 500 lần gọi PUBLISH từ runner và khoảng 1.000 client-phút nếu giữ tất cả kết nối trong toàn bộ ramp và cửa sổ gửi. Dùng số mẫu/byte/phút thực tế, số rule/action và request downstream để ước tính tiền. Tính riêng MQTT retransmission, log, retry và tải nền. Budget là tín hiệu theo dõi chi phí.

Sao chép `config.example.json` vào `.local/simulator/config.dev.json`. B/C điền thông tin dev, các giá trị dư địa `available_*` và tham chiếu bằng chứng quota, máy phát, ngân sách, pipeline. Chỉ đặt `approved: true` khi các đầu vào đã được duyệt. `--synced-clock` dành cho máy phát có giờ UTC đã kiểm chứng. Mặc định mẫu dùng `UNSYNCED` và timestamp null.

## T4.3 · Runner và bằng chứng

Sau khi B/C duyệt gate, chạy thử với một danh tính ảo được provision dành riêng cho smoke test. Khi smoke đã qua và có bằng chứng T3.3, dùng inventory 10/100 nguồn cho nghiệm thu tải. Trong ví dụ, các file inventory và config dưới `.local` đã được chuẩn bị ở các bước trên.

```powershell
$py = '.\.venv\Scripts\python.exe'
$base = '.local/simulator'
& $py -m simulator.runner run --live --inventory "$base/cohort-dev.json" `
  --approved-inventory "$base/inventory-dev.json" --config "$base/config.dev.json" `
  --private-dir "$base/private-dev" --checkpoint "$base/dev-seq.sqlite3" `
  --seed 3141 --synced-clock --output "$base/dev-run01"
```

Thêm `--init-checkpoint` lần đầu sau khi xác nhận `first_seq` của toàn bộ danh tính. Dùng lại cùng checkpoint cho các lượt dev sau. Tạo thư mục đầu ra mới cho mỗi lượt.

- Hết ramp mà thiếu client đang kết nối, runner ghi `ramp_incomplete`, ghi số thực tế và kết thúc với mã 2. Cửa sổ 5 mốc chỉ bắt đầu khi đủ N client đang kết nối.
- Mỗi mốc có tối đa một lần publish QoS 1 cho mỗi nguồn. Runner đóng phiên sau ACK hoặc sau lỗi/timeout. Mốc còn lại dùng kết nối mới. Mẫu đã tạo giữ nguyên trong ledger khi mất ACK hoặc vắng kết nối. Runner đánh dấu mốc lỡ và tiếp tục theo lịch cố định.
- `manifest.json` lưu số client thực, peak, phút kết nối, CPU process và kết quả từng mốc. `events.jsonl` lưu lần thử và kết quả CONNECT/PUBLISH. `generated.jsonl` là nguồn G, có `env`, `device_id`, `seq` và `sample_hash` để C đối chiếu với DynamoDB/S3 sau khi drain. PUBACK xác nhận broker đã nhận bản tin; kết quả hai kho lấy từ pipeline.
- `run_id` trong inventory là nhãn cohort dùng trong prefix S3 của consumer. `run_id` trong manifest là tên riêng của lượt chạy. Khi cohort được dùng lại, C lấy đúng các cặp `device_id/seq` từ ledger của lượt để đối chiếu.

Các tệp offline chỉ dùng để kiểm code và cấu hình. T4.4 cần sáu lượt AWS dev có bằng chứng và đối chiếu riêng.

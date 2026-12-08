// Host harness: chạy trực tiếp queue.c/telemetry.c/delivery.c production.
// Chỉ thay transport và API log/error, không chép lại thuật toán đang kiểm.
#include <assert.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "delivery.h"

static int64_t now_ms;
static unsigned publish_calls, event_index;
static bool no_ack, offline, mutate_queue, slow_connect, wrong_ack, late_ack;
static uint64_t session = 1;
static char last_payload[TELEMETRY_BUFFER_SIZE];
static sample_queue_t *active_queue;
static publish_token_t latest;

const char *esp_err_to_name(esp_err_t e) { return e == ESP_OK ? "ESP_OK" : "ERROR"; }
int64_t transport_now_ms(void) { return now_ms; }
void transport_clock(bool *s, int64_t *epoch) { if (s) *s = true; if (epoch) *epoch = 1794873600; }
void transport_close(void) { session++; }
esp_err_t transport_init(void) { return ESP_OK; }
transport_result_t transport_connect(int64_t deadline) {
    if (offline) { now_ms = deadline; return TRANSPORT_TIMEOUT; }
    if (slow_connect) now_ms += 19000;
    return TRANSPORT_READY;
}
transport_result_t transport_publish(const char *p, size_t size, int64_t deadline, publish_token_t *token) {
    assert(now_ms < deadline);
    assert(size < sizeof(last_payload));
    memcpy(last_payload, p, size); last_payload[size] = 0;
    *token = latest = (publish_token_t){session, (int)++publish_calls};
    event_index = 0;
    if (mutate_queue) {
        sample_t s = {.seq=21, .read_ok=true, .temperature_milli_c=25000};
        assert(queue_push(active_queue, &s) == ESP_OK);
        mutate_queue = false;
    }
    return TRANSPORT_READY;
}
transport_result_t transport_next_event(int64_t deadline, transport_event_t *e) {
    if (no_ack) { now_ms=deadline; return TRANSPORT_TIMEOUT; }
    now_ms = late_ack ? deadline : now_ms + 10;
    if (wrong_ack && event_index++ < 2) {
        assert(active_queue->count > 0); // Chưa được xóa khi chỉ có ACK sai.
        *e = (transport_event_t){TRANSPORT_EVENT_PUBACK, latest.session, latest.packet_id};
        if (event_index == 1) e->session--; else e->packet_id++;
    } else *e = (transport_event_t){TRANSPORT_EVENT_PUBACK, latest.session, latest.packet_id};
    return TRANSPORT_READY;
}
static void reset(sample_queue_t *q, delivery_t *d, unsigned count) {
    now_ms=0;publish_calls=0;session=1;event_index=0;
    no_ack=offline=mutate_queue=slow_connect=wrong_ack=late_ack=false;
    active_queue=q;
    assert(queue_init(q)==ESP_OK);
    assert(delivery_init(d,(telemetry_identity_t){"esp32-01","boot-test"})==ESP_OK);
    for (unsigned i=1;i<=count;i++) {
        sample_t s={.seq=i,.read_ok=true,.temperature_milli_c=25321,.humidity_milli_pct=65001};
        assert(queue_push(q,&s)==ESP_OK);
    }
}
int main(int argc, char **argv) {
    sample_queue_t q; delivery_t d;
    reset(&q,&d,1);
    if (argc>1 && strcmp(argv[1],"emit")==0) {
        sample_t samples[6];
        for (unsigned i=0;i<6;i++) samples[i]=(sample_t){
            .seq=UINT64_MAX-5+i,.read_ok=(i%2==0),.temperature_milli_c=-12345,
            .humidity_milli_pct=99999,.clock_synced=(i%3==0),.sample_epoch_s=1794873600};
        char output[2048];size_t size;
        assert(telemetry_encode(&d.identity,samples,6,true,1794873600,output,sizeof(output),&size)==ESP_OK);
        puts(output);return 0;
    }
    // Bình thường chỉ 1 mẫu, ACK sai session và sai packet không xóa mẫu.
    wrong_ack=true;
    assert(delivery_flush(&d,&q)==ESP_OK);
    assert(q.count==0 && d.pending_count==0 && d.ignored_acks==2 && publish_calls==1);
    // Thiếu ACK: giữ queue và pending; retry dùng cùng mẫu và cùng canonical data.
    reset(&q,&d,2);no_ack=true;
    assert(delivery_flush(&d,&q)==ESP_ERR_TIMEOUT && now_ms==20000);
    assert(q.count==2 && d.pending_count==2);
    char first[2048];strcpy(first,last_payload);
    no_ack=false;wrong_ack=true;
    assert(delivery_flush(&d,&q)==ESP_OK && q.count==0);
    assert(strcmp(first,last_payload)==0 && d.acknowledged_samples==2);
    // Adapter trả event đúng nhưng tại/sau deadline: vẫn không xóa.
    reset(&q,&d,1);late_ack=true;
    assert(delivery_flush(&d,&q)==ESP_ERR_TIMEOUT && q.count==1 && d.pending_count==1);
    // Queue đã drop seq1: ACK [1,2,3] không được xóa seq4.
    reset(&q,&d,20);
    sample_t batch[3]={q.items[0],q.items[1],q.items[2]};
    sample_t extra={.seq=21};assert(queue_push(&q,&extra)==ESP_OK);
    assert(q.dropped==1);
    assert(queue_remove_acked(&q,batch,3)==ESP_OK);
    assert(q.count==18 && q.items[q.head].seq==4 && q.dropped==1);
    // ACK lặp hoặc mẫu không còn trong queue không xóa thêm.
    assert(queue_remove_acked(&q,batch,3)==ESP_OK && q.count==18);
    // Batch sai thứ tự không được sửa queue.
    sample_queue_t before=q;sample_t reversed[2]={{.seq=5},{.seq=4}};
    assert(queue_remove_acked(&q,reversed,2)==ESP_ERR_INVALID_ARG);
    assert(memcmp(&q,&before,sizeof(q))==0);
    // Queue rỗng và ring quay vòng nhiều lần.
    assert(queue_init(&q)==ESP_OK);
    for (uint64_t seq=1;seq<=65;seq++) { sample_t s={.seq=seq};assert(queue_push(&q,&s)==ESP_OK); }
    sample_t copied[6];size_t count;
    assert(queue_peek_batch(&q,copied,6,&count)==ESP_OK && count==6 && copied[0].seq==46);
    assert(queue_remove_acked(&q,copied,6)==ESP_OK && q.count==14 && q.items[q.head].seq==52);
    // Backlog 20 mẫu drain trong các batch 6,6,6,2.
    reset(&q,&d,20);
    assert(delivery_flush(&d,&q)==ESP_OK && publish_calls==4 && d.acknowledged_samples==20);
    // Drop xảy ra trong lúc publish; phải giữ mẫu mới để gửi batch sau.
    reset(&q,&d,20);mutate_queue=true;
    assert(delivery_flush(&d,&q)==ESP_OK && q.count==0 && q.dropped==1 && d.acknowledged_samples==21);
    // Connect hết ngân sách: không publish, pending không mất.
    reset(&q,&d,1);offline=true;
    assert(delivery_flush(&d,&q)==ESP_ERR_TIMEOUT && publish_calls==0 && q.count==1 && now_ms==20000);
    // Deadline dùng chung, không cộng 20s riêng cho ACK sau connect 19s.
    reset(&q,&d,1);slow_connect=true;no_ack=true;
    assert(delivery_flush(&d,&q)==ESP_ERR_TIMEOUT && now_ms==20000);
    // Encoder lỗi tham số/buffer/range không tạo payload để gửi.
    char output[2048];size_t size=123;
    assert(telemetry_encode(&d.identity,d.pending,1,false,0,output,10,&size)==ESP_ERR_INVALID_SIZE && size==0);
    assert(telemetry_encode(&d.identity,d.pending,0,false,0,output,sizeof(output),&size)==ESP_ERR_INVALID_ARG);
    d.pending[0].temperature_milli_c=126000;
    assert(telemetry_encode(&d.identity,d.pending,1,false,0,output,sizeof(output),&size)==ESP_ERR_INVALID_ARG);
    puts("PASS: production C queue/encoder/delivery scenarios");
    return 0;
}

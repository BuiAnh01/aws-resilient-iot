# T3.2 · Raw object and sample hash

- **task:** [T3.2](../../docs/tasks.md). Owner Ngo Duc Anh, reviewer Bui Quang Nam Anh.
- **code:** `cloud/canonical.py`; cases in `contracts/canonical-cases.json`
- **status:** READY

The hash identifies the content of a sample. It is the SHA-256 of a JSON object with sorted keys and no spaces, built from 7 fields:

`device_id`, `seq`, `sample_ts`, `clock_quality`, `status`, `temperature_c`, `humidity_pct`.

`boot_id`, `publish_ts` and the receive time are left out, so a sample resent after a reboot or a network retry keeps its hash. Numbers are normalized first, so `28.5` and `28.50` give the same hash.

| Case | Expected | Result |
| --- | --- | --- |
| Same sample resent after a reboot (new `boot_id`, `publish_ts`) | Same hash | PASS |
| Clock not set (`UNSYNCED`, `sample_ts = null`) | Valid hash with `null` | PASS |
| Sensor error (`READ_ERROR`, values `null`) | Valid hash with `null` | PASS |
| `28.5` vs `28.50` | Same hash | PASS |
| One value changed | Different hash | PASS |

Tests: `tests/test_canonical.py`, 5 tests, OK.

Each sample is stored as one S3 object at `raw/env={env}/source={source}/run_id={run_id}/device_id={device}/seq={seq}.json`. It holds the sample, its hash, the receive time and the first `publish_ts`.

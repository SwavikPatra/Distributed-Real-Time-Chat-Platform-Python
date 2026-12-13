# Locust load test — Python port

Load test of the Python/FastAPI implementation only. The 50K / p99 299 ms figures in the Go
repository belong to the Go implementation and are **not** claimed here.

## Setup

- Machine: 12 cores, ~11 GB RAM. Server, Postgres 16, Redis 7 and the Locust generator all on one
  box (generator co-located, so numbers are conservative).
- Server: `uvicorn app.main:app --host 127.0.0.1 --port 8010 --workers 3
  --timeout-graceful-shutdown 15`.
- Tool: Locust 2.48.0, Python 3.12.3 (`loadtest/locustfile.py`).
- Provisioning (outside the measurement): 10 accounts, each owning one group; 10 WS/HTTP users
  share those accounts round-robin. No signup/login bcrypt cost inside the measured run.
- User mix: `ChatHttpUser` weight 1 (GET group list, GET history limit=50, POST message save-only),
  `ChatWsUser` weight 3 (one socket each; send a message with a unique `client_msg_id` and wait for
  the echo that returns through Redis). Task wait time 1–2 s.
- Latency = request/echo end-to-end as measured by Locust; "failures" are errors/timeouts.

Commands (run from repo root):

```bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8010 --workers 3
.venv/bin/locust -f loadtest/locustfile.py --headless \
  -u 100 -r 20 --run-time 30s --host http://127.0.0.1:8010 \
  --csv loadtest/results/locust_100
.venv/bin/locust -f loadtest/locustfile.py --headless \
  -u 500 -r 50 --run-time 40s --host http://127.0.0.1:8010 \
  --csv loadtest/results/locust_500
```

## Results

| Users | Ramp | Duration | Requests | Failures | p50 | p95 | p99 | WS echoes | WS p99 | req/s |
|------:|-----:|---------:|---------:|---------:|----:|----:|----:|----------:|-------:|------:|
| 100 | 20/s | 30 s | 1 587 | 0 (0%) | 2 ms | 5 ms | 17 ms | 1 194 | 6 ms | 53 |
| 500 | 50/s | 40 s | 10 524 | 0 (0%) | 3 ms | 26 ms | 50 ms | 7 904 | 29 ms | 261 |

Raw CSV output is in `loadtest/results/` (`*_stats.csv`, `*_failures.csv`).

### Why the numbers look like this

Requests were the same shapes repeated with random content/UUIDs (group list, history, REST save,
WS echo). No request size or complexity was varied deliberately, so the p50→p99 spread inside a run
comes from runtime conditions — co-located generator CPU contention, Postgres/Redis jitter, gevent
scheduling, the ramp phase, and WS fan-out to group peers.

I ran the tiers twice. The first attempt used 0.5–1.5 s task waits: at 500 users it produced
14 031 requests in 40 s (~341 req/s) with 0 failures but p95 ≈ 390 ms and p99 ≈ 870 ms, plus a
Locust "CPU usage above 90%" warning. The reported numbers above are from the second run with
1.0–2.0 s waits: 10 524 requests in 40 s (~261 req/s), p95 26 ms and p99 50 ms. In other words the
lower latency partly reflects a **lower offered rate**, not a change in the server. The CSVs in
`loadtest/results/` are from the reported (second) run.

## What I did not measure / limitations

- **1000 users was attempted but is not reported.** The single-process Locust generator exceeded
  90% CPU, produced 144 failures (~1%) and an artificial p99 of ~6 s. That is a generator limit,
  not a clean server measurement; a proper 1K run needs distributed Locust workers. I am not
  claiming 1K.
- One message per echo per task, no sustained sender/receiver fan-out model like the Go generator
  (which used senders × 2 msg/s across scaled groups for 30 s and reported delivery loss across
  12 M deliveries). "0 failures" here means no Locust request errors, not a measured delivery-loss
  percentage over millions of frames.
- No server-side RSS sampling, no `/stats`, no multi-box run, no WAN/browser path.
- Reported numbers are from one local run at the lower (1–2 s wait) rate on a non-idle box; treat
  them as a modest baseline, not a ceiling.

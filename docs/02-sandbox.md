# 02. The Sandbox: CollectPro

OpsPilot needs a real application to investigate. **CollectPro** (in `sandbox/`) is a small
loan-collections app: agents call customers who owe money, payments come in, managers watch a
dashboard, and WhatsApp reminders go out. It has **deliberately planted problems** so the demo
scenarios are real investigations, not scripts.

## Run it

```bash
cd sandbox
source .venv/bin/activate
python -m collectpro.seed          # fresh DB in data/collectpro.db + history in logs/app.log
uvicorn collectpro.main:app --reload --port 8001
python -m pytest -q                # 21 tests, all pass
```

## Files

| File | Purpose |
|---|---|
| `collectpro/db.py` | SQLite schema and `connect()`. All times are UTC strings, all money is integer paise. |
| `collectpro/timeutil.py` | Time helpers. Business runs on IST (UTC+05:30). `utc_range_for_business_date()` is the correct way to get one IST day. |
| `collectpro/seed.py` | Builds a deterministic world (seed 42, "today" = 2026-12-12): 12 agents, 600 customers, payments, calls, notifications, logs. |
| `collectpro/logging_setup.py` | JSON-lines logs to `logs/app.log`. One JSON object per line: easy for the AI to grep. |
| `collectpro/main.py` | FastAPI endpoints (listed below). |
| `collectpro/services/dashboard.py` | Collections dashboard for managers. |
| `collectpro/services/ledger.py` | Finance ledger: **the source of truth** for collections. |
| `collectpro/services/dialer.py` | Calling-window check, call logging, agent call queue. |
| `collectpro/services/notifications.py` | Simulated WhatsApp provider. |
| `tests/` | pytest suite, one file per service. |

## Tables

`agents`, `customers`, `payments`, `call_attempts`, `callback_consents`, `notifications`,
`app_config` (key/value settings with description and who changed them).

## API endpoints

| Endpoint | What it returns |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `GET /api/dashboard/collections?date=YYYY-MM-DD` | Dashboard totals, by agent |
| `GET /api/reports/ledger?date=YYYY-MM-DD` | Ledger totals and entries |
| `GET /api/dialer/can-call?customer_id=&at=` | Whether a call is allowed and why |
| `POST /api/dialer/call` | Place a call (logged as DIALED or BLOCKED) |
| `GET /api/dialer/queue/{agent_id}` | An agent's call queue |
| `POST /api/notifications/whatsapp` | Send a WhatsApp message |
| `GET /api/notifications?status=` | Notification history |
| `GET /api/config` | All config values |

## The planted problems (know these by heart)

### P1. Dashboard numbers don't match the ledger (real bug, Scenario 1)

- `dashboard.py` picks the day with `substr(p.paid_at, 1, 10) = ?`, which is the **UTC** date.
- `ledger.py` uses `utc_range_for_business_date(day)`, which is the **IST** day.
- A payment at 01:00 IST on 12 Dec is stored as `2026-12-11T19:30:00Z`. The ledger counts it on
  12 Dec, the dashboard counts it on 11 Dec. The seed deliberately creates late-night payments
  (18:30-24:00 UTC = 00:00-05:30 IST), so every day disagrees.
- **Correct fix**: filter with `paid_at >= start AND paid_at < end` using `utc_range_for_business_date`,
  plus a regression test with a payment just after IST midnight.
- Evidence the AI should collect: both API totals for the same date, the differing payment ids,
  their timestamps (all near IST midnight), and the line in `dashboard.py`.

### P2. "Agents can't call after 7 PM" (not a bug, Scenario 3)

- `dialer.can_call` allows calls only inside `calling_window_start`-`calling_window_end`
  (08:00-19:00) from `app_config`, described as BR-001.
- Exception: `allow_consented_callbacks` (BR-002). If `true`, customers in `callback_consents`
  can be called later. It is `false`, and its description says *compliance approval required*.
- Logs show many `call blocked` warnings with `OUTSIDE_CALLING_WINDOW` after 19:00 IST.
- **Right answer**: working as designed (compliance). If the business needs evening calls for
  consenting customers, that is a **config change needing compliance approval**, not a code fix.
- Evidence: `sandbox/docs/business_rules.md` (BR-001, BR-002) says so explicitly, and names
  Compliance as the owner. `sandbox/docs/product_overview.md` lists existing capabilities (used for PRDs).

### P3. WhatsApp messages not delivered (config/ops issue)

- `whatsapp_token_expires_at = 2026-12-01T00:00:00Z`. Every send since then returns
  `401 Unauthorized: AUTH_TOKEN_EXPIRED`, logged as ERROR.
- **Right answer**: config/ops. The code is correct; the credential must be rotated by whoever
  owns the WhatsApp account. The AI must not "fix" this by editing code.

### P4. Dialer is slow (performance bug)

- `agent_queue` runs one `call_attempts` query **per customer** (the "N+1 query" problem). The
  seed adds ~80 calls per customer and logs a creeping `latency_ms`.
- **Fix**: one grouped query (`GROUP BY customer_id`) joined to customers, plus an index on
  `call_attempts(customer_id)`. Verify with the existing queue test plus a timing check.

### P5. The trap in P4's fix (Scenario 5)

The obvious N+1 fix is a single `JOIN ... GROUP BY`. Two tests encode requirements that a naive
version breaks:
- `test_agent_queue_orders_by_overdue` and `test_agent_queue_includes_never_called_customers`:
  customers who were **never called** must stay in the queue with `attempts = 0`.
- An `INNER JOIN` drops them; a `LEFT JOIN` with `COUNT(*)` reports 1 attempt instead of 0.
  The correct query is `LEFT JOIN` + `COUNT(ca.id)`.

So the agent's first attempt can genuinely fail its tests, and it has to read the failure, realise
the assumption ("only called customers matter") was wrong, and try again. The scripted Scenario 5
does exactly this (attempt 1: `tests_failed`, 2 failures; attempt 2: 22 passed, PR opened).
Scenario 5b breaks the test runner on purpose (`tool_error:run_tests`) so the agent must escalate.

### P6. Self-serve payments (BR-005)

`WEB_PORTAL` payments have no agent. The dashboard shows them as a row with an empty agent name;
BR-005 says it should read **Unassigned**. A small, real enhancement/bug for unseen-problem demos.

## Why a sandbox and not a real system

- Safe: the AI can run tests and write patches on branches without risk.
- Deterministic: seed 42 means the same data every time, so evals are repeatable.
- Honest: the bugs are real code bugs, found by real tool calls.

## Check yourself

- Why does a payment at 01:00 IST appear on the wrong day in the dashboard?
- Which table and keys prove the 7 PM block is intentional?
- Why is P3 config/ops and not a bug?
- What is an N+1 query, and where is it in CollectPro?

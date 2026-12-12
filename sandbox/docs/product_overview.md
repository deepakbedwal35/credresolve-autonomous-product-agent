# CollectPro Product Overview

CollectPro supports a loan-collections operation: agents call customers with overdue loans,
customers pay through several channels, managers track daily collections, and customers get
WhatsApp payment reminders.

## Users
- **Collection agents** (~12 across four regions): work a call queue, place calls, record outcomes.
- **Team leads / operations managers**: watch the collections dashboard, manage agent productivity.
- **Finance**: reconciles collections using the ledger report.
- **Compliance**: owns calling rules and data policy.

## Existing capabilities

| Capability | Where | Notes |
|---|---|---|
| Collections dashboard | `GET /api/dashboard/collections?date=` | Daily total and per-agent breakdown |
| Finance ledger | `GET /api/reports/ledger?date=` | Source of truth, JSON only |
| Calling-window enforcement | `GET /api/dialer/can-call`, `POST /api/dialer/call` | BR-001/BR-002 |
| Agent call queue | `GET /api/dialer/queue/{agent_id}` | Assigned customers sorted by overdue amount, with attempt count and last attempt |
| Call outcomes | `call_attempts` table | CONNECTED, NO_ANSWER, BUSY, PROMISE_TO_PAY, BLOCKED |
| WhatsApp reminders | `POST /api/notifications/whatsapp` | `payment_reminder` template |
| Evening-callback consents | `callback_consents` table | Captured, used only if the flag is on |

## Not available today
- Downloading any report as a file (CSV/Excel). The ledger is API/JSON only.
- Queue ordering by anything other than overdue amount (no best-time-to-call, no propensity score).
- Call recording, transcription or summaries.
- Agent productivity reporting (calls per hour, connect rate) beyond raw `call_attempts` rows.

## Known metrics (from data)
- Agents make roughly 80 call attempts per customer over 30 days.
- About 35% of attempts connect; about 10% end in a promise to pay.

# CollectPro Business Rules

Owner: Compliance & Operations. These rules are authoritative. Code that disagrees with a rule is
a bug in the code; a request that disagrees with a rule needs the rule owner's approval.

## BR-001: Calling window (regulatory)
Collections calls may be placed only between **08:00 and 19:00 in the customer's local time**.
This follows the regulator's fair-practices code for recovery agents. Calls outside the window are
blocked and logged with `OUTSIDE_CALLING_WINDOW`.
- Config: `calling_window_start`, `calling_window_end` in `app_config`.
- Owner: Compliance. Changing either value requires written Compliance approval.
- This is intentional behaviour, not a defect.

## BR-002: Consented evening callbacks
A customer may explicitly ask to be called back later in the day (for example, because they work
day shifts). Their consent and preferred window are stored in `callback_consents`.
- Calls outside BR-001's window are allowed **only** for customers with a consent on file **and**
  only when `allow_consented_callbacks = true`.
- The flag is `false` by default. Enabling it requires Compliance approval.
- Customers without consent stay blocked even when the flag is on.

## BR-003: Business day
The business operates on India Standard Time (IST, UTC+05:30). Every daily figure (dashboard,
ledger, reports, targets) uses the **IST calendar day**: 00:00-24:00 IST, which is 18:30 UTC on the
previous date to 18:30 UTC. Timestamps are stored in UTC.

## BR-004: Source of truth for collections
The **finance ledger** (`/api/reports/ledger`) is the source of truth. The operations dashboard must
show the same totals as the ledger for the same business day.

## BR-005: What counts as collected
Only payments with status `SUCCESS` count. `FAILED` and `REFUNDED` payments are excluded.
Payments without an assigned agent (self-serve channels) still count toward the total and appear
in the per-agent breakdown as **Unassigned**.

## BR-006: WhatsApp notifications
- Send only to customers with `whatsapp_opt_in = 1`; others are recorded as `SKIPPED_OPT_OUT`.
- Only provider-approved templates may be used.
- The WhatsApp Business API access token is owned by the **Integrations team**. Rotating it is an
  operational task (no code change). Expiry is tracked in `whatsapp_token_expires_at`.

## BR-007: Customer data in exports
Any export or download that leaves CollectPro must follow the data-minimisation policy owned by
Compliance. Fields containing personal data (phone numbers, loan account numbers) need explicit
Compliance sign-off before they are included.

## Ownership

| Area | Owning team | Escalation contact role |
|---|---|---|
| Dashboard and reports | Analytics Engineering | engineer |
| Dialer and calling rules | Telephony Engineering | engineer |
| Calling window, consents, data policy | Compliance | approver |
| WhatsApp provider and credentials | Integrations | engineer |
| Product roadmap | Product | pm |

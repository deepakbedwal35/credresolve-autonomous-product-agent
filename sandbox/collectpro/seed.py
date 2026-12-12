"""Build a fresh, deterministic CollectPro database and a history of application logs.

Usage:  python -m collectpro.seed
"""
import json
import random
from datetime import datetime, timedelta, timezone

from .db import connect, db_path, init_schema
from .logging_setup import log_path
from .timeutil import format_utc

RNG = random.Random(42)
TODAY = datetime(2026, 12, 12, tzinfo=timezone.utc)  # "now" for the seeded world
REGIONS = ["NORTH", "SOUTH", "EAST", "WEST"]
FIRST = ["Aarav", "Vivaan", "Aditya", "Isha", "Ananya", "Diya", "Kabir", "Meera", "Rohan", "Sara",
         "Arjun", "Neha", "Karan", "Pooja", "Rahul", "Simran", "Vikram", "Zoya", "Nikhil", "Tara"]
LAST = ["Sharma", "Verma", "Iyer", "Reddy", "Khan", "Das", "Patel", "Singh", "Nair", "Gupta"]

N_AGENTS = 12
N_CUSTOMERS = 600
CALLS_PER_CUSTOMER = 80
WHATSAPP_TOKEN_EXPIRY = "2026-12-01T00:00:00Z"

CONFIG = [
    ("calling_window_start", "08:00", "Earliest local time a collections call may be placed (BR-001)."),
    ("calling_window_end", "19:00", "Latest local time a collections call may be placed (BR-001)."),
    ("allow_consented_callbacks", "false",
     "Allow calls outside the window to customers who requested an evening callback (BR-002). Compliance approval required."),
    ("whatsapp_token_expires_at", WHATSAPP_TOKEN_EXPIRY, "Expiry of the WhatsApp Business API access token."),
    ("whatsapp_template_payment_reminder", "APPROVED", "Provider approval status of the payment_reminder template."),
]


def _name() -> str:
    return f"{RNG.choice(FIRST)} {RNG.choice(LAST)}"


def _rand_ts(day_start: datetime, start_hour: float, end_hour: float) -> datetime:
    """Random UTC moment between two hour offsets from a UTC midnight."""
    seconds = RNG.uniform(start_hour * 3600, end_hour * 3600)
    return day_start + timedelta(seconds=int(seconds))


def seed() -> dict:
    path = db_path()
    if path.exists():
        path.unlink()
    conn = connect(path)
    init_schema(conn)
    log_lines: list[dict] = []

    def logline(ts: datetime, level: str, logger: str, msg: str, **fields):
        log_lines.append({"ts": format_utc(ts), "level": level, "logger": f"collectpro.{logger}", "msg": msg, **fields})

    now = format_utc(TODAY)
    conn.executemany(
        "INSERT INTO app_config (key, value, description, updated_by, updated_at) VALUES (?, ?, ?, 'system', ?)",
        [(k, v, d, now) for k, v, d in CONFIG],
    )

    agents = []
    for i in range(1, N_AGENTS + 1):
        region = REGIONS[(i - 1) % len(REGIONS)]
        agents.append((i, _name(), region, f"team-{region.lower()}"))
    conn.executemany("INSERT INTO agents VALUES (?, ?, ?, ?)", agents)

    customers = []
    for i in range(1, N_CUSTOMERS + 1):
        agent = agents[(i - 1) % N_AGENTS]
        customers.append((
            i, _name(), f"+9198{RNG.randint(10000000, 99999999)}", agent[2], f"LN{100000 + i}",
            RNG.randint(2_000, 150_000) * 100, 0 if RNG.random() < 0.12 else 1, agent[0],
        ))
    conn.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, ?)", customers)

    # Payments over the last 14 days. Customers pay at all hours, including late night IST,
    # which is the previous calendar day in UTC (18:30-24:00 UTC = 00:00-05:30 IST).
    payments = []
    for d in range(14, 0, -1):
        day = TODAY - timedelta(days=d)
        for _ in range(RNG.randint(90, 130)):
            cust = RNG.choice(customers)
            r = RNG.random()
            if r < 0.80:
                ts = _rand_ts(day, 2.5, 18.5)        # 08:00-24:00 IST
            else:
                ts = _rand_ts(day, 18.5, 24.0)       # 00:00-05:30 IST next day
            status = RNG.choices(["SUCCESS", "FAILED", "REFUNDED"], [0.88, 0.08, 0.04])[0]
            channel = RNG.choice(["UPI", "UPI", "NETBANKING", "CARD", "FIELD_CASH", "WEB_PORTAL"])
            agent_id = None if channel == "WEB_PORTAL" else cust[7]   # self-serve: no agent (BR-005)
            payments.append((cust[0], agent_id, RNG.randint(500, 25_000) * 100, status, channel, format_utc(ts)))
    conn.executemany(
        "INSERT INTO payments (customer_id, agent_id, amount_paise, status, channel, paid_at) VALUES (?, ?, ?, ?, ?, ?)",
        payments,
    )

    # Call history. Agents keep trying after 19:00 IST; those attempts are blocked.
    calls = []
    for cust in customers:
        for _ in range(CALLS_PER_CUSTOMER):
            day = TODAY - timedelta(days=RNG.randint(1, 30))
            ts = _rand_ts(day, 2.5, 15.5)               # 08:00-21:00 IST
            local_hour = (ts.hour + 5.5 + ts.minute / 60) % 24
            if local_hour >= 19:
                calls.append((cust[7], cust[0], format_utc(ts), "BLOCKED", "OUTSIDE_CALLING_WINDOW"))
            else:
                outcome = RNG.choices(["CONNECTED", "NO_ANSWER", "BUSY", "PROMISE_TO_PAY"], [0.35, 0.40, 0.15, 0.10])[0]
                calls.append((cust[7], cust[0], format_utc(ts), outcome, None))
    calls.sort(key=lambda c: c[2])
    conn.executemany(
        "INSERT INTO call_attempts (agent_id, customer_id, attempted_at, outcome, blocked_reason) VALUES (?, ?, ?, ?, ?)",
        calls,
    )
    for c in calls[-4000:]:
        if c[3] == "BLOCKED":
            logline(datetime.fromisoformat(c[2].replace("Z", "+00:00")), "WARNING", "dialer", "call blocked",
                    agent_id=c[0], customer_id=c[1], allowed=False, reason="OUTSIDE_CALLING_WINDOW", window="08:00-19:00")

    # Some customers asked to be called in the evening (they work day shifts).
    consenting = RNG.sample(customers, 25)
    conn.executemany(
        "INSERT INTO callback_consents VALUES (?, ?, ?)",
        [(c[0], format_utc(TODAY - timedelta(days=RNG.randint(3, 40))), "19:00-21:00") for c in consenting],
    )

    # WhatsApp reminders. The provider token expired on 2026-12-01, every send since has failed.
    expiry = datetime.fromisoformat(WHATSAPP_TOKEN_EXPIRY.replace("Z", "+00:00"))
    notifs = []
    for d in range(25, 0, -1):
        day = TODAY - timedelta(days=d)
        for _ in range(80):
            cust = RNG.choice(customers)
            ts = _rand_ts(day, 3.5, 12.5)
            if not cust[6]:
                status, error = "SKIPPED_OPT_OUT", None
            elif ts >= expiry:
                status, error = "FAILED", "401 Unauthorized: AUTH_TOKEN_EXPIRED"
                logline(ts, "ERROR", "notifications", "whatsapp failed", customer_id=cust[0],
                        template="payment_reminder", error=error)
            else:
                status, error = "SENT", None
            notifs.append((cust[0], "WHATSAPP", "payment_reminder", status, error, format_utc(ts)))
    conn.executemany(
        "INSERT INTO notifications (customer_id, channel, template, status, error, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        notifs,
    )

    # Dialer queue latency has been creeping up as call history grows.
    for d in range(30, 0, -1):
        day = TODAY - timedelta(days=d)
        growth = (30 - d) / 30
        for _ in range(6):
            latency = round(RNG.uniform(300, 600) + growth * RNG.uniform(1500, 4000), 1)
            logline(_rand_ts(day, 3, 13), "INFO", "dialer", "agent queue built",
                    agent_id=RNG.randint(1, N_AGENTS), size=50, latency_ms=latency)

    conn.commit()
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ["agents", "customers", "payments", "call_attempts", "callback_consents", "notifications"]}
    conn.close()

    lp = log_path()
    lp.parent.mkdir(parents=True, exist_ok=True)
    log_lines.sort(key=lambda l: l["ts"])
    lp.write_text("".join(json.dumps(l) + "\n" for l in log_lines))
    counts["log_lines"] = len(log_lines)
    return counts


if __name__ == "__main__":
    for table, n in seed().items():
        print(f"{table:20s} {n}")
    print(f"database: {db_path()}\nlogs:     {log_path()}")

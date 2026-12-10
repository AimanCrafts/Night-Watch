# NightWatch Sentinel

A real-time fraud engine for banks. Analysts write fraud rules in plain English, and NightWatch applies them to every transfer, cash-out, card payment and bill payment through the night. Each one is approved, held for an analyst, or declined, and the engine can always show why.

Built for the **Byte City AI Hackathon, Mission 01**.

![The Risk Desk console: 97 payments approved, 6 held and 41 declined in one night](docs/images/overview.png)

- [How it works](#how-it-works)
- [Run it locally](#run-it-locally)
- [API](#api)
- [The Risk Desk console](#the-risk-desk-console)
- [Deploy](#deploy)
- [Configuration](#configuration)
- [Tests](#tests)
- [Project layout](#project-layout)
- [Design decisions](#design-decisions)
- [Security](#security)

## How it works

```mermaid
flowchart LR
    bank([Bank events]) -->|POST /decide| seq[Put in order,<br/>drop duplicates]
    seq --> pipe[Decide]
    pipe -->|decision and reason| bank
    rules([Rules in English]) --> comp[Rule compiler]
    comp --> pipe
    pipe --> db[(Postgres journal)]
    db -.->|replayed after a restart| pipe
    pipe --> ui[Risk Desk console]
```

**1. Rules arrive in English and become conditions.** For example:

> If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest.

compiles to

```
HOLD  ACCOUNT_TAKEOVER
  f.failed_logins_45m     >= 2
  f.mins_since_sim_swap   <= 60
```

A language model writes only the condition. Ordinary code reads the outcome (hold, decline, freeze), then checks the model's work: every number in the text must be used, and every fact must exist. If the check fails, the model gets one more try with the problems listed. The model never sees customer data and never decides a payment.

**2. Events are put back in order.** They can arrive late, twice, or out of order. The engine waits briefly for a missing event, then moves on. A repeated event always gets its original answer.

**3. Each payment is checked in a fixed order:**

| Step | Check | Result |
|---|---|---|
| 1 | Is money coming in? | Approve and credit it |
| 2 | Is the account frozen? | Decline: `ACCOUNT_FROZEN` |
| 3 | Is there enough money? | If not, decline: `INSUFFICIENT_FUNDS` |
| 4 | Does any rule match? | That rule's decision, or the ruleset's default |
| 5 | If held, are analysts free this hour? | If not, approve: `HOLD_CAPACITY_EXCEEDED` |

**4. Everything is journaled.** With Postgres connected, each event is saved in one round trip, and the engine rebuilds its state from the journal after a crash. In a 600-event test it was killed twice mid-night, recovered in under a second, and gave byte-identical answers to all 600 events when they were sent again. Half of its answers took 1.1 ms or less, and 99% took 3.8 ms or less.

## Run it locally

You need **Python 3.12** and **Node.js 20.19 or newer**. Postgres is optional.

**macOS or Linux**

```bash
git clone https://github.com/AimanCrafts/Night-Watch.git
cd Night-Watch

cp .env.example .env              # then set GEMINI_API_KEY and CONSOLE_TOKEN
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
(cd frontend && npm ci && npm run build)

cd backend
../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/AimanCrafts/Night-Watch.git
cd Night-Watch

copy .env.example .env            # then set GEMINI_API_KEY and CONSOLE_TOKEN
py -3.12 -m venv .venv
.venv\Scripts\pip install -r backend\requirements-dev.txt
cd frontend; npm ci; npm run build; cd ..

cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Then open:

- **Console:** http://127.0.0.1:8000/console (sign in with your `CONSOLE_TOKEN`)
- **Health check:** http://127.0.0.1:8000/health

To try it with data, open **Replay a night** in the console and load [`backend/tests/data/night0.json`](backend/tests/data/night0.json).

Good to know:

- Without `DATABASE_URL`, everything is kept in memory and lost on restart. With it, the tables are created on first start.
- Always use one worker. The live state of each night is held inside the process.
- To work on the console, keep the engine running, run `npm run dev` in `frontend/`, and open http://127.0.0.1:5173/console/.

## API

| Endpoint | Purpose | Auth |
|---|---|---|
| `GET /health` | Returns `{"status":"ok"}` | None |
| `POST /decide` | Takes one event, returns one decision | None |
| `GET /console` | The Risk Desk console | Page is open, data needs the token |
| `/api/console/*` | Data for the console. It can't change a night | `Authorization: Bearer <CONSOLE_TOKEN>` |

A night starts with a `SESSION_START` event, which carries the accounts, the rules and the limits. A `TRANSFER` later that night looks like this:

```json
{
  "session_id": "S-014",
  "seq": 6,
  "received_at": "2026-12-10T23:20:03+06:00",
  "ts": "2026-12-10T23:20:00+06:00",
  "type": "TRANSFER",
  "customer": { "id": "C-113", "segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 30000,
                "home_geo": "Rajshahi", "account_age_days": 1460, "last_active_days": 1 },
  "account_id": "A-113",
  "rail": "NPSB",
  "device_id": "D-ff02",
  "geo": "Dhaka",
  "counterparty": { "account_id": "X-771", "bank": "Eastern Bank", "name": "Rakib Traders", "first_seen": null },
  "amount": 15000,
  "memo": "invest bonus"
}
```

and gets this answer:

```json
{
  "decision": "HOLD",
  "reason_codes": ["ACCOUNT_TAKEOVER"],
  "matched_rules": ["R-ATO-03"],
  "actions": [],
  "balance_after": 65000,
  "facts": {
    "f.mins_since_sim_swap": 15,
    "counterparty.is_new": true,
    "f.out_count_10m": 0,
    "f.failed_logins_45m": 2
  },
  "explanation": "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, counterparty.is_new=true, f.out_count_10m=0, f.failed_logins_45m=2."
}
```

Events that don't move money, such as logins and SIM swaps, get `"decision": "ACK"`. Errors look like `{"error": "STALE_SEQ"}`:

| Status | Error | Meaning |
|---|---|---|
| 400 | `MALFORMED_JSON`, `MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_TYPE`, `UNKNOWN_ACCOUNT`, `UNKNOWN_SESSION` | The event is not valid |
| 409 | `PAYLOAD_MISMATCH` | This sequence number was already used with different content |
| 409 | `STALE_SEQ` | The event arrived after the engine stopped waiting for it |
| 413 | `PAYLOAD_TOO_LARGE` | The body is over 64 KB |
| 503 | `BUSY`, `TIMEOUT` | The engine could not answer in time |

## The Risk Desk console

The console shows what the engine did and why. Open any payment to see the facts the rules read, and each rule's condition next to the actual values:

![A held transfer, with the matching rule's conditions and the values they were compared with](docs/images/event.png)

| Page | What it shows |
|---|---|
| **Overview** | The latest night at a glance, and every night with its decisions |
| **Night** | A timeline of every event, the rules, the accounts, and the holds against analyst capacity |
| **Rule compiler** | Type any rule in English and watch it being translated and checked |
| **Replay a night** | Send a recorded night to the engine and compare each answer with the expected one |
| **Send an event** | Build one event by hand and send it |

Every view has its own link, such as `#/night/S-014/event/6`. The console works on phones and tablets, in light and dark.

<details>
<summary>More screenshots</summary>

**One night, filtered to declined payments**

![The timeline of one night, showing only declined payments](docs/images/night.png)

**Rules in English next to how the engine reads them**

![Three rules, each with its English text and its compiled condition](docs/images/rules.png)

</details>

## Deploy

You need a Linux VM (Ubuntu or Debian) with ports 22, 80 and 443 open, SSH access to it, and a filled-in `.env` on your own computer.

```bash
infra/deploy.sh ubuntu@203.0.113.7                      # use your VM's user and IP address
infra/deploy.sh ubuntu@203.0.113.7 night.example.com    # or with your own domain
```

The script copies the code and settings, installs Docker if needed, starts the engine, Postgres 16 and Caddy, then replays Night 0 against the new address. HTTPS is automatic. Without a domain, the address is the VM's IP as `203-0-113-7.sslip.io`.

<details>
<summary>Deploy by hand instead</summary>

On the VM, with Docker installed:

```bash
git clone https://github.com/AimanCrafts/Night-Watch.git
cd Night-Watch
cp .env.example .env     # set DOMAIN, POSTGRES_PASSWORD, LLM_PROVIDER, GEMINI_API_KEY and CONSOLE_TOKEN
docker compose -f infra/docker-compose.yml --env-file .env up -d --build
```

Then check it:

```bash
curl https://YOUR_DOMAIN/health
python3 backend/scripts/replay_night.py https://YOUR_DOMAIN backend/tests/data/night0.json   # expect 7/7
```

</details>

Run one instance only, and don't redeploy while a night is being graded, because each deploy restarts the engine.

## Configuration

Settings come from `.env` in the repository root. [`.env.example`](.env.example) lists them all.

| Setting | What it does |
|---|---|
| `LLM_PROVIDER` | `gemini` or `anthropic` |
| `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` | The key for that provider. Use a billed key: Gemini's free tier is too small for a full night of new rules |
| `CONSOLE_TOKEN` | The console's password, long and random. Without it, the console is off |
| `DATABASE_URL` | Postgres connection. Optional locally, and set for you by Docker Compose |
| `DOMAIN`, `POSTGRES_PASSWORD` | For deployment only |
| `LLM_MODEL`, `LLM_FALLBACK_MODEL`, `LLM_EFFORT`, `LLM_HEDGE_S` | Optional tuning of the rule compiler |

| | Gemini | Claude |
|---|---|---|
| **Main model** | `gemini-3.5-flash` | `claude-opus-5-5` |
| **Fallback** | `gemini-3.5-flash-lite`, started if the main model is silent for 3.5 seconds | `claude-sonnet-5-5`, after a failure |

Translations are cached and shared by every night, so each rule is translated once.

## Tests

From `backend/`, on macOS or Linux:

```bash
../.venv/bin/python -m pytest -q
../.venv/bin/python scripts/replay_night.py http://127.0.0.1:8000 tests/data/night0.json    # engine must be running
```

On Windows, use `..\.venv\Scripts\python.exe` instead. There are 57 tests. Two need a scratch Postgres database, and are skipped unless `TEST_DATABASE_URL` points at one.

## Project layout

| Path | What's in it |
|---|---|
| [`backend/app/engine/`](backend/app/engine) | Validation, event order, features, rule evaluation, the decision steps, the ledger |
| [`backend/app/compiler/`](backend/app/compiler) | English rules to conditions: outcome parser, model clients, verifier, cache |
| [`backend/app/db/`](backend/app/db), [`backend/migrations/`](backend/migrations) | The Postgres journal and recovery |
| [`backend/app/console/`](backend/app/console) | The console's API |
| [`backend/app/devtools/`](backend/app/devtools), [`backend/scripts/`](backend/scripts) | Replaying a recorded night |
| [`backend/tests/`](backend/tests) | Tests, and the Night 0 reference data |
| [`frontend/`](frontend) | The Risk Desk console (React, TypeScript, Vite) |
| [`infra/`](infra) | Docker Compose, Caddy, the deploy script |

## Design decisions

Where the brief left room, we chose:

- **Several rules match:** the most severe decision wins (decline, then hold, then approve). `reason_codes` lists every matched rule's reason, in the order the rules were checked.
- **`facts` in the answer:** every fact read by any active rule, in rule order, with `null` when a fact is missing. It appears only when the rules were reached.
- **A rule isn't translated in time:** it can't match yet. The engine answers within 8 seconds rather than wait, and retries a failed translation after 30 seconds.
- **The database goes down:** the engine keeps answering from memory.

## Security

- Secrets live only in `.env`, which is never committed.
- Only rule text is sent to the language model. Its output is parsed as data and never run.
- Every SQL query uses bound parameters.
- `/decide` is public by design, and protected by strict validation, a 64 KB limit and caps on buffered events and nights.
- The console's API can't change a night, its token is compared in constant time, and its pages have a strict content security policy.

## License

[MIT](LICENSE)

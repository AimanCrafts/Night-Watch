# NightWatch Sentinel

Byte City AI Hackathon, Mission 01: a fraud rule engine. The graded part is one HTTPS service:

- `GET /health` returns `{"status":"ok"}`
- `POST /decide` takes one event and returns one decision

The **Risk Desk console** at `/console` is not graded. It lets the team inspect what the engine did and why.

**Status:**
- **Engine:** passes Night 0 exactly, in-process and over HTTP. 46 backend tests pass.
- **Rule compiler:** Gemini is wired in and was tested live.
- **Console:** built.
- **Not done yet:** deployment, and a test of the Postgres journal (see "Still to do").

## Run locally (Windows)

Run these from the repo root:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r backend\requirements-dev.txt
copy .env.example .env            # then fill in GEMINI_API_KEY and CONSOLE_TOKEN
cd frontend; npm ci; npm run build; cd ..

cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Then open:
- **Engine:** http://127.0.0.1:8000/health
- **Console:** http://127.0.0.1:8000/console, using the `CONSOLE_TOKEN` from `.env`

Checks:

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q                                              # 46 tests
..\.venv\Scripts\python.exe scripts\replay_night.py http://127.0.0.1:8000 tests\data\night0.json
```

**Console development:** with the engine running, run `cd frontend; npm run dev` and open http://127.0.0.1:5173/console/. The dev proxy adds the token from `.env`, so you are not asked for it.

Notes:
- Without `DATABASE_URL`, the engine keeps everything in memory, and it is lost on restart.
- The app reads `.env` itself. Keys never go in code or git.

## The console (`/console`)

| Page | What you can inspect |
|---|---|
| **Overview** | Nights in memory, events answered, compiler status, time budgets, and every night with its decision mix |
| **Night** | Tiles: approve, hold and decline counts, duplicates, mismatches, stale and given-up seqs. Tabs: **Timeline** (each event's decision, reasons, rules, balance, time to answer), **Rules** (each ruleset, its rule texts, compiled condition trees, who translated them, compile attempts), **Accounts**, **Holds & capacity** (hourly analyst capacity meters, hold status, fraud payees) |
| **Event drawer** | Click any event. It shows the facts the rules read, each live rule's condition tree with the actual value of every fact (so you can see why a rule did or did not fire), and the raw event and stored response |
| **Rule compiler** | Compile any English rule live. It shows the outcome parser's reading, the verifier result, each LLM attempt with timings, and the whole translation cache |
| **Replay a night** | Load a night JSON and send it to `/decide` the way the grader does. Each answer is diffed against the expected one |
| **Send an event** | Hand-craft events from templates and post them to `/decide` |

Every view is linkable, for example `#/night/S-014/event/6` or `#/night/S-014/rules`. The console API (`/api/console/*`) is read-only and needs `Authorization: Bearer <CONSOLE_TOKEN>`. Without `CONSOLE_TOKEN` the console is off (404). `/decide` never needs or checks a token.

## Rule compiler (LLM)

| Setting | Gemini (current) | Claude |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `anthropic` |
| Key | `GEMINI_API_KEY` | `ANTHROPIC_API_KEY`, or `ant auth login` |
| Models | `gemini-3.5-flash`, falling back to `gemini-3.5-flash-lite` | `claude-opus-5-5`, falling back to `claude-sonnet-5-5` |
| Speed settings | low thinking level; 8 s cut-off per call; the fallback starts in parallel if the primary is silent for 3.5 s | 20 s cut-off; the fallback is used only after a failure |

Flow for each rule:
1. The cache is checked first. It is shared by every night, and saved to Postgres when the journal is on.
2. The outcome (decision, reason, freeze, stop) comes from a deterministic parser.
3. The condition comes from the LLM.
4. A deterministic verifier checks it: facts are on the whitelist, every number and quoted string from the text is used, and the result agrees with the parsed outcome.
5. If the verifier finds problems, the model gets one retry with that feedback. If that also fails, the engine uses the best-effort answer.

`SESSION_START` and `RULES_UPDATE` wait up to 6 s for compiles. A money event waits up to 6.5 s, measured from its arrival.

Only rule text is ever sent to the LLM. LLM output is parsed as JSON, never executed.

## Deploy (one Linux VM with Docker)

```bash
git clone <repo> && cd <repo>
cp .env.example .env     # DOMAIN, POSTGRES_PASSWORD, LLM_PROVIDER=gemini, GEMINI_API_KEY, CONSOLE_TOKEN (long random)
docker compose -f infra/docker-compose.yml --env-file .env up -d --build
python3 backend/scripts/replay_night.py https://$DOMAIN backend/tests/data/night0.json   # expect 7/7
```

- **No domain?** Use the VM's IP as `1-2-3-4.sslip.io`. Caddy gets the HTTPS certificate automatically.
- **What the image contains:** it builds the console and runs the engine with 1 worker, next to Postgres 16 and Caddy.
- **Live service rules:** one instance only. No redeploy and no commit after 10:00 PM, and keep the service up until Dec 12, 10:00 PM.

## Layout and owners

| Path | What it does | Owner |
|---|---|---|
| `backend/app/compiler/` | Outcome parser, LLM clients (`llm.py` Claude, `gemini.py`), verifier, cache, parallel fallback | M1 |
| `backend/app/engine/` | Validation, sequencer (order, duplicates, gap timer), features, evaluator, decision pipeline, ledger | M2 |
| `backend/app/db/`, `backend/migrations/`, `infra/` | Postgres journal (`nw_apply` = one round trip per event), recovery, Docker, Caddy | M3 |
| `frontend/`, `backend/app/console/`, `backend/app/core/security.py` | Risk Desk console, console API, security headers | M4 |
| `backend/app/devtools/replay.py`, `backend/scripts/` | Replay a night file and diff the answers | all |

## Team assumptions to confirm

- **Several matching rules (no `stop`):** the most severe decision wins, DECLINE > HOLD > APPROVE.
  - `reason_codes` lists every matched rule's reason, in evaluation order.
  - The logic is in `combine()` in `engine/pipeline.py`.
- **`facts`:** lists every built-in and `f.*` fact read by any enabled, compiled rule.
  - Facts appear in rule order, with `null` when missing. `event.*` facts are never echoed.
  - `facts` is present only when the rule engine ran.
- **Uncompiled rules:** a rule whose translation is not ready in time cannot match. The engine never blocks past 8 s. A failed compile is retried 30 s later.
- **Oversized bodies:** a body over 64 KB gets `413 PAYLOAD_TOO_LARGE`.

## Still to do

- [ ] **Deploy** to a VM with HTTPS and submit the URL before 10:00 PM. The 9:15 PM target is to have Night 0 passing on the deployed URL.
- [ ] **Verify the Postgres journal** on the VM. Restart the backend container, re-send an old event, and the stored answer must come back.
- [ ] **Gemini quota:** the key is free tier. Check https://ai.dev/rate-limit, and turn on billing if the daily limit is small.
- [ ] Rotate the Gemini key after the event, because it was shared in chat.

## Security checklist

- `.env` is gitignored, and only `.env.example` (names, no values) is committed.
- Check `git log -p | grep -i key` before every push.
- All SQL lives in `db/repo.py` and uses `$n` parameters only.
- `/decide` has no auth, cookie or rate limit. It is protected by a 64 KB body cap, strict validation, and per-night buffer and night-count limits.
- The console needs a bearer token, compared in constant time. Its API is read-only. The token lives in sessionStorage only.
- API docs and OpenAPI are disabled. Every response carries security headers. `/console` gets its own strict CSP (`script-src 'self'`).

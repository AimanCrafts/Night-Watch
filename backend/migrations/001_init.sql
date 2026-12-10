-- NightWatch Sentinel schema (design doc §4).
-- Every engine table is keyed by session_id first, so nights never share state.
-- Money is always BIGINT Taka. ledger_entries holds the money truth;
-- accounts.available_balance is a cache that the reconciliation query proves.

CREATE TYPE event_status AS ENUM ('PROCESSED', 'GIVEN_UP');
CREATE TYPE decision_t   AS ENUM ('APPROVE', 'HOLD', 'DECLINE', 'ACK');
CREATE TYPE hold_status  AS ENUM ('OPEN', 'RELEASED', 'CAPTURED');

CREATE TABLE sessions (
  session_id        TEXT PRIMARY KEY,
  night_start       TIMESTAMPTZ NOT NULL,
  night_end         TIMESTAMPTZ NOT NULL,
  hold_cap_per_hour INT NOT NULL CHECK (hold_cap_per_hour >= 0),
  gap_timeout_ms    INT NOT NULL,
  next_seq          BIGINT NOT NULL DEFAULT 2,
  ended             BOOLEAN NOT NULL DEFAULT false,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE customers (               -- profile upserted from the customer's first event
  session_id       TEXT REFERENCES sessions ON DELETE CASCADE,
  customer_id      TEXT,
  segment          TEXT,
  age_band         TEXT,
  account_age_days INT,
  last_active_days INT,
  avg_monthly_out  BIGINT,
  home_geo         TEXT,
  PRIMARY KEY (session_id, customer_id)
);

CREATE TABLE accounts (
  session_id        TEXT,
  account_id        TEXT,
  customer_id       TEXT NOT NULL,
  opening_balance   BIGINT NOT NULL CHECK (opening_balance >= 0),
  available_balance BIGINT NOT NULL CHECK (available_balance >= 0),
  frozen_at_seq     BIGINT,             -- NULL = not frozen
  PRIMARY KEY (session_id, account_id),
  FOREIGN KEY (session_id, customer_id) REFERENCES customers ON DELETE CASCADE
);

CREATE TABLE rulesets (
  session_id       TEXT REFERENCES sessions ON DELETE CASCADE,
  from_seq         BIGINT,              -- live from this seq
  version          TEXT,
  default_decision decision_t NOT NULL,
  default_reason   TEXT NOT NULL,
  compiled_ok      BOOLEAN NOT NULL,
  PRIMARY KEY (session_id, from_seq)
);

CREATE TABLE rules (
  session_id TEXT,
  from_seq   BIGINT,
  rule_id    TEXT,
  priority   BIGINT NOT NULL,
  enabled    BOOLEAN NOT NULL,
  text       TEXT NOT NULL,
  text_hash  TEXT NOT NULL,
  compiled   JSONB,                     -- {when, then, stop}; NULL if not compiled yet
  PRIMARY KEY (session_id, from_seq, rule_id),
  FOREIGN KEY (session_id, from_seq) REFERENCES rulesets ON DELETE CASCADE
);

CREATE TABLE compile_cache (           -- global: every night shares it
  text_hash  TEXT PRIMARY KEY,
  text       TEXT NOT NULL,
  compiled   JSONB NOT NULL,
  model      TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE events (
  session_id   TEXT REFERENCES sessions ON DELETE CASCADE,
  seq          BIGINT,
  status       event_status NOT NULL,
  type         TEXT,
  ts           TIMESTAMPTZ,
  payload      JSONB,                   -- NULL when GIVEN_UP
  payload_hash TEXT,                    -- duplicate identity, received_at excluded
  account_id   TEXT GENERATED ALWAYS AS (payload->>'account_id') STORED,
  customer_id  TEXT GENERATED ALWAYS AS (payload#>>'{customer,id}') STORED,
  PRIMARY KEY (session_id, seq)
);
CREATE INDEX ev_acct_ts ON events (session_id, account_id, ts);
CREATE INDEX ev_cust_ts ON events (session_id, customer_id, ts);

CREATE TABLE responses (               -- idempotency: a duplicate gets exactly this row
  session_id  TEXT,
  seq         BIGINT,
  http_status INT NOT NULL,
  body        JSON NOT NULL,            -- JSON, not JSONB: JSONB would reorder the keys
  PRIMARY KEY (session_id, seq),
  FOREIGN KEY (session_id, seq) REFERENCES events ON DELETE CASCADE
);

CREATE TABLE ledger_entries (          -- append-only, double-entry
  entry_id   BIGSERIAL PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE,
  seq        BIGINT NOT NULL,           -- the event that caused it
  txn_group  UUID NOT NULL,             -- the two legs of one movement
  account_id TEXT NOT NULL,             -- A-..., or EXTERNAL / HOLD_SUSPENSE
  amount     BIGINT NOT NULL CHECK (amount <> 0),  -- + credit, - debit
  kind       TEXT NOT NULL CHECK (kind IN ('CREDIT', 'DEBIT', 'HOLD', 'RELEASE', 'CAPTURE')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX le_acct ON ledger_entries (session_id, account_id);
CREATE INDEX le_group ON ledger_entries (txn_group);

CREATE TABLE holds (
  session_id          TEXT REFERENCES sessions ON DELETE CASCADE,
  seq                 BIGINT,
  account_id          TEXT NOT NULL,
  amount              BIGINT NOT NULL CHECK (amount > 0),
  receiver_account_id TEXT,             -- INTERNAL transfers only
  hour_bucket         TIMESTAMPTZ NOT NULL,
  status              hold_status NOT NULL DEFAULT 'OPEN',
  resolved_by_seq     BIGINT,
  PRIMARY KEY (session_id, seq)
);

CREATE TABLE hold_capacity (
  session_id  TEXT REFERENCES sessions ON DELETE CASCADE,
  hour_bucket TIMESTAMPTZ,              -- start of the Dhaka hour
  used        INT NOT NULL DEFAULT 0,
  cap         INT NOT NULL,
  CHECK (used <= cap),
  PRIMARY KEY (session_id, hour_bucket)
);

CREATE TABLE fraud_payees (
  session_id       TEXT REFERENCES sessions ON DELETE CASCADE,
  payee_account_id TEXT,
  confirmed_by_seq BIGINT NOT NULL,
  PRIMARY KEY (session_id, payee_account_id)
);

-- console side (no session_id; own DB role)
CREATE TABLE app_users (
  user_id       BIGSERIAL PRIMARY KEY,
  email         TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,          -- argon2id
  role          TEXT NOT NULL CHECK (role IN ('ANALYST', 'ADMIN'))
);
CREATE TABLE auth_sessions (
  token_hash TEXT PRIMARY KEY,          -- sha256 of the cookie value
  user_id    BIGINT NOT NULL REFERENCES app_users ON DELETE CASCADE,
  csrf_token TEXT NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE audit_log (
  id     BIGSERIAL PRIMARY KEY,
  actor  TEXT,
  action TEXT NOT NULL,
  target TEXT,
  ip     INET,
  at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One event = one transaction = one round trip. The engine sends everything the event
-- changes as one JSON document; this function writes it atomically under the
-- session's advisory lock. Called only as `SELECT nw_apply($1::jsonb)`.
CREATE OR REPLACE FUNCTION nw_apply(d jsonb) RETURNS void
LANGUAGE plpgsql AS $fn$
DECLARE
  sid text   := d->>'session_id';
  sq  bigint := (d->>'seq')::bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(sid, 0));

  IF jsonb_typeof(d->'session') = 'object' THEN
    INSERT INTO sessions (session_id, night_start, night_end, hold_cap_per_hour, gap_timeout_ms)
    VALUES (sid, (d#>>'{session,night_start}')::timestamptz, (d#>>'{session,night_end}')::timestamptz,
            (d#>>'{session,hold_cap}')::int, (d#>>'{session,gap_timeout_ms}')::int)
    ON CONFLICT (session_id) DO NOTHING;

    INSERT INTO customers (session_id, customer_id)
    SELECT DISTINCT sid, a->>'customer_id' FROM jsonb_array_elements(d->'accounts') a
    ON CONFLICT DO NOTHING;

    INSERT INTO accounts (session_id, account_id, customer_id, opening_balance, available_balance)
    SELECT sid, a->>'account_id', a->>'customer_id', (a->>'balance')::bigint, (a->>'balance')::bigint
    FROM jsonb_array_elements(d->'accounts') a
    ON CONFLICT DO NOTHING;
  END IF;

  INSERT INTO events (session_id, seq, status, type, ts, payload, payload_hash)
  VALUES (sid, sq, (d->>'status')::event_status, d->>'type', (d->>'ts')::timestamptz,
          d->'payload', d->>'payload_hash')
  ON CONFLICT (session_id, seq) DO NOTHING;

  IF jsonb_typeof(d->'body') = 'string' THEN   -- sent as JSON text, so its key order survives
    INSERT INTO responses (session_id, seq, http_status, body)
    VALUES (sid, sq, (d->>'http_status')::int, (d->>'body')::json)
    ON CONFLICT (session_id, seq) DO NOTHING;
  END IF;

  IF jsonb_typeof(d->'customer') = 'object' THEN
    UPDATE customers c SET
      segment          = d#>>'{customer,segment}',
      age_band         = d#>>'{customer,age_band}',
      account_age_days = (d#>>'{customer,account_age_days}')::int,
      last_active_days = (d#>>'{customer,last_active_days}')::int,
      avg_monthly_out  = (d#>>'{customer,avg_monthly_out}')::bigint,
      home_geo         = d#>>'{customer,home_geo}'
    WHERE c.session_id = sid AND c.customer_id = d#>>'{customer,id}' AND c.segment IS NULL;
  END IF;

  INSERT INTO ledger_entries (session_id, seq, txn_group, account_id, amount, kind)
  SELECT sid, sq, (l->>'txn_group')::uuid, l->>'account_id', (l->>'amount')::bigint, l->>'kind'
  FROM jsonb_array_elements(COALESCE(d->'ledger', '[]'::jsonb)) l;

  UPDATE accounts a SET available_balance = (b->>'available')::bigint
  FROM jsonb_array_elements(COALESCE(d->'balances', '[]'::jsonb)) b
  WHERE a.session_id = sid AND a.account_id = b->>'account_id';

  IF d->>'freeze' IS NOT NULL THEN
    UPDATE accounts SET frozen_at_seq = sq
    WHERE session_id = sid AND account_id = d->>'freeze' AND frozen_at_seq IS NULL;
  END IF;

  IF jsonb_typeof(d->'hold_new') = 'object' THEN
    INSERT INTO holds (session_id, seq, account_id, amount, receiver_account_id, hour_bucket)
    VALUES (sid, sq, d#>>'{hold_new,account_id}', (d#>>'{hold_new,amount}')::bigint,
            d#>>'{hold_new,receiver}', (d#>>'{hold_new,bucket}')::timestamptz)
    ON CONFLICT DO NOTHING;
    INSERT INTO hold_capacity (session_id, hour_bucket, used, cap)
    VALUES (sid, (d#>>'{hold_new,bucket}')::timestamptz, 1, (d#>>'{hold_new,cap}')::int)
    ON CONFLICT (session_id, hour_bucket) DO UPDATE SET used = hold_capacity.used + 1;
  END IF;

  IF jsonb_typeof(d->'hold_resolve') = 'object' THEN
    UPDATE holds SET status = (d#>>'{hold_resolve,status}')::hold_status, resolved_by_seq = sq
    WHERE session_id = sid AND seq = (d#>>'{hold_resolve,seq}')::bigint AND status = 'OPEN';
  END IF;

  IF d->>'fraud_payee' IS NOT NULL THEN
    INSERT INTO fraud_payees (session_id, payee_account_id, confirmed_by_seq)
    VALUES (sid, d->>'fraud_payee', sq)
    ON CONFLICT DO NOTHING;
  END IF;

  IF jsonb_typeof(d->'ruleset') = 'object' THEN
    INSERT INTO rulesets (session_id, from_seq, version, default_decision, default_reason, compiled_ok)
    VALUES (sid, sq, d#>>'{ruleset,version}', (d#>>'{ruleset,default_decision}')::decision_t,
            d#>>'{ruleset,default_reason}', (d#>>'{ruleset,compiled_ok}')::boolean)
    ON CONFLICT DO NOTHING;
    INSERT INTO rules (session_id, from_seq, rule_id, priority, enabled, text, text_hash, compiled)
    SELECT sid, sq, r->>'id', (r->>'priority')::bigint, (r->>'enabled')::boolean,
           r->>'text', r->>'text_hash', r->'compiled'
    FROM jsonb_array_elements(d#>'{ruleset,rules}') r
    ON CONFLICT DO NOTHING;
  END IF;

  UPDATE sessions
  SET next_seq = GREATEST(next_seq, sq + 1),
      ended    = ended OR COALESCE((d->>'ended')::boolean, false)
  WHERE session_id = sid;
END
$fn$;

-- Reconciliation (design doc §10): both queries must return zero rows.
CREATE VIEW reconcile_accounts AS
SELECT a.session_id, a.account_id, a.available_balance,
       a.opening_balance + COALESCE(SUM(l.amount), 0) AS ledger_balance
FROM accounts a
LEFT JOIN ledger_entries l ON l.session_id = a.session_id AND l.account_id = a.account_id
GROUP BY a.session_id, a.account_id, a.available_balance, a.opening_balance
HAVING a.available_balance <> a.opening_balance + COALESCE(SUM(l.amount), 0);

CREATE VIEW reconcile_groups AS
SELECT session_id, txn_group, SUM(amount) AS total
FROM ledger_entries
GROUP BY session_id, txn_group
HAVING SUM(amount) <> 0;

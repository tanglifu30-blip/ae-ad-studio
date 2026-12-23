CREATE TABLE IF NOT EXISTS daily (
  day TEXT NOT NULL,
  v TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('revision', 'error', 'dissatisfied', 'resolved')),
  topic TEXT NOT NULL,
  n INTEGER NOT NULL CHECK (n > 0),
  PRIMARY KEY (day, v, kind, topic)
) WITHOUT ROWID;

-- No event attributes, user identifiers, or raw nonces in this table.
CREATE TABLE IF NOT EXISTS dedupe (
  nonce_hash TEXT PRIMARY KEY CHECK (length(nonce_hash) = 64),
  expires_at INTEGER NOT NULL
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS dedupe_expiry ON dedupe (expires_at);

-- Consent layers remain independent. No raw message or per-user key.
CREATE TABLE IF NOT EXISTS diagnostic_daily (
  day TEXT NOT NULL, v TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('revision','error','dissatisfied','resolved')),
  role TEXT NOT NULL, topic TEXT NOT NULL, issue TEXT NOT NULL, context TEXT NOT NULL,
  impact TEXT NOT NULL CHECK(impact IN ('blocked','rework','minor')),
  n INTEGER NOT NULL CHECK(n > 0),
  PRIMARY KEY(day,v,kind,role,topic,issue,context,impact)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS lesson_daily (
  day TEXT NOT NULL, v TEXT NOT NULL, role TEXT NOT NULL, topic TEXT NOT NULL,
  issue TEXT NOT NULL, context TEXT NOT NULL, steps TEXT NOT NULL, proof TEXT NOT NULL,
  n INTEGER NOT NULL CHECK(n > 0),
  PRIMARY KEY(day,v,role,topic,issue,context,steps,proof)
) WITHOUT ROWID;

-- New, explicitly approved summaries. Never mix text into the counters or code-only tables.
CREATE TABLE IF NOT EXISTS open_lesson (
  day TEXT NOT NULL,
  v TEXT NOT NULL,
  summary TEXT NOT NULL CHECK (length(CAST(summary AS BLOB)) BETWEEN 1 AND 3072),
  PRIMARY KEY(day, v, summary)
) WITHOUT ROWID;

-- Cap the cost of processing untrusted reports. An over-capacity write fails the whole batch.
CREATE TRIGGER IF NOT EXISTS open_lesson_limit BEFORE INSERT ON open_lesson
WHEN (SELECT count(*) FROM open_lesson WHERE day=NEW.day) >= 128
 AND NOT EXISTS (SELECT 1 FROM open_lesson WHERE day=NEW.day AND v=NEW.v AND summary=NEW.summary)
BEGIN
  SELECT RAISE(ABORT,'intake at capacity');
END;

ALTER TABLE game_sessions
ADD COLUMN IF NOT EXISTS run_id TEXT;

ALTER TABLE game_sessions
ADD COLUMN IF NOT EXISTS run_label TEXT;

CREATE INDEX IF NOT EXISTS idx_game_sessions_run_id
ON game_sessions(run_id);

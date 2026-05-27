-- Synthetic Data Engine: Schema
-- Run once to initialise the database

-- Drop and recreate for clean slate (remove in production)
DROP TABLE IF EXISTS training_signals CASCADE;
DROP TABLE IF EXISTS action_log CASCADE;
DROP TABLE IF EXISTS agent_memory CASCADE;
DROP TABLE IF EXISTS agent_perceptions CASCADE;
DROP TABLE IF EXISTS world_state CASCADE;
DROP TABLE IF EXISTS game_sessions CASCADE;
DROP TABLE IF EXISTS scenarios CASCADE;

-- Scenarios: GM holds full solution before agents see anything
CREATE TABLE scenarios (
    scenario_id         TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    description         TEXT,
    solution            JSONB NOT NULL,   -- full GM ground truth
    room_config         JSONB NOT NULL,   -- room contents per agent
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Game sessions: one row per run
CREATE TABLE game_sessions (
    session_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    scenario_id         TEXT REFERENCES scenarios(scenario_id),
    run_id              TEXT,            -- groups stages belonging to one arc/run
    run_label           TEXT,            -- human label: baseline, epoch_01, smallmodel_v3
    model_assignments   JSONB NOT NULL,   -- {"A": "claude-sonnet-4-5", "B": "gpt-4o"}
    role_conditions     JSONB NOT NULL,   -- which agent has which role
    status              TEXT DEFAULT 'active',  -- active | complete | abandoned | unstable
    outcome             TEXT,            -- win | stuck | instability | timeout
    turn_count          INTEGER DEFAULT 0,
    started_at          TIMESTAMPTZ DEFAULT NOW(),
    ended_at            TIMESTAMPTZ
);

-- World state: current state of every object in every room
CREATE TABLE world_state (
    id                  SERIAL PRIMARY KEY,
    session_id          UUID REFERENCES game_sessions(session_id),
    room_id             TEXT NOT NULL,
    object_id           TEXT NOT NULL,
    object_state        JSONB NOT NULL,  -- {"examined": false, "value": "4", "relevant": true}
    updated_at          TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(session_id, room_id, object_id)
);

-- Agent perceptions: what each agent is currently permitted to see
CREATE TABLE agent_perceptions (
    id                  SERIAL PRIMARY KEY,
    session_id          UUID REFERENCES game_sessions(session_id),
    agent_id            TEXT NOT NULL,   -- "A" or "B"
    room_id             TEXT NOT NULL,
    perceived_state     JSONB NOT NULL,
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Agent memory: scratch pad and committed memory log
CREATE TABLE agent_memory (
    id                  SERIAL PRIMARY KEY,
    session_id          UUID REFERENCES game_sessions(session_id),
    agent_id            TEXT NOT NULL,
    memory_type         TEXT NOT NULL,   -- "scratch" | "committed"
    content             TEXT NOT NULL,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Action log: every action attempted, GM verdict, outcome
CREATE TABLE action_log (
    id                  SERIAL PRIMARY KEY,
    session_id          UUID REFERENCES game_sessions(session_id),
    agent_id            TEXT NOT NULL,
    agent_state         TEXT NOT NULL,   -- SURVEY | ACTION | REFLECT
    tool_called         TEXT NOT NULL,
    parameters          JSONB NOT NULL,
    gm_verdict          TEXT NOT NULL,   -- correct | suboptimal | wrong | impossible | premature | incomplete | overclaim | win
    verdict_detail      TEXT,            -- human-readable explanation of verdict
    outcome             JSONB,           -- what actually happened as a result
    turn_number         INTEGER NOT NULL,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Training signals: GM-generated ground truth labels derived from action log
CREATE TABLE training_signals (
    id                  SERIAL PRIMARY KEY,
    action_log_id       INTEGER REFERENCES action_log(id),
    session_id          UUID REFERENCES game_sessions(session_id),
    agent_id            TEXT NOT NULL,
    correct_tool        BOOLEAN,
    correct_target      BOOLEAN,
    correct_timing      BOOLEAN,
    collaboration_required BOOLEAN,
    correct_content     BOOLEAN,         -- did the message contain the right information?
    repair_triggered    BOOLEAN DEFAULT FALSE,  -- did this action follow a miscommunication?
    signal_type         TEXT,            -- observation | communication | assembly | repair | metacognitive
    score               FLOAT,           -- 0.0 to 1.0
    notes               TEXT,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Indexes for common query patterns
CREATE INDEX idx_action_log_session ON action_log(session_id);
CREATE INDEX idx_action_log_agent ON action_log(session_id, agent_id);
CREATE INDEX idx_world_state_session ON world_state(session_id);
CREATE INDEX idx_training_signals_session ON training_signals(session_id);
CREATE INDEX idx_agent_memory_session_agent ON agent_memory(session_id, agent_id, memory_type);
CREATE INDEX idx_game_sessions_run_id ON game_sessions(run_id);

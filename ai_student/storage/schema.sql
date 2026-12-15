PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS students (
    student_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'archived')),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    schema_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS student_states (
    student_id TEXT PRIMARY KEY
        REFERENCES students(student_id) ON DELETE RESTRICT,
    state_version INTEGER NOT NULL DEFAULT 1 CHECK (state_version >= 1),
    day_index INTEGER CHECK (day_index IS NULL OR day_index >= 0),
    state_json TEXT NOT NULL,
    data_origin TEXT NOT NULL
        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),
    source_schema_version TEXT NOT NULL,
    last_transition_id TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learning_events (
    event_id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE RESTRICT,
    timestamp TEXT NOT NULL,
    day_index INTEGER NOT NULL CHECK (day_index >= 0),
    session_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    subject TEXT NOT NULL,
    knowledge_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    input_json TEXT NOT NULL,
    observation_json TEXT NOT NULL,
    evidence_source TEXT NOT NULL,
    data_origin TEXT NOT NULL
        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),
    schema_version TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    start_time TEXT,
    end_time TEXT,
    duration_seconds REAL CHECK (duration_seconds IS NULL OR duration_seconds >= 0),
    data_source TEXT NOT NULL DEFAULT 'manual'
);

CREATE TABLE IF NOT EXISTS state_transitions (
    transition_id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE RESTRICT,
    trigger_event_id TEXT NOT NULL
        REFERENCES learning_events(event_id) ON DELETE RESTRICT,
    before_state_json TEXT NOT NULL,
    after_state_json TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    update_method TEXT NOT NULL,
    model_version TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS state_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE RESTRICT,
    timestamp TEXT NOT NULL,
    day_index INTEGER NOT NULL CHECK (day_index >= 0),
    state_json TEXT NOT NULL,
    source TEXT NOT NULL,
    data_origin TEXT NOT NULL
        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),
    transition_id TEXT
        REFERENCES state_transitions(transition_id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    schema_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_points (
    knowledge_id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    chapter TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    difficulty REAL NOT NULL DEFAULT 0.5 CHECK (difficulty >= 0 AND difficulty <= 1),
    prerequisites_json TEXT NOT NULL DEFAULT '[]',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    data_origin TEXT NOT NULL
        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    schema_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assessments (
    assessment_id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE RESTRICT,
    knowledge_id TEXT
        REFERENCES knowledge_points(knowledge_id) ON DELETE RESTRICT,
    event_id TEXT
        REFERENCES learning_events(event_id) ON DELETE RESTRICT,
    timestamp TEXT NOT NULL,
    score REAL,
    max_score REAL CHECK (max_score IS NULL OR max_score > 0),
    outcome TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    data_origin TEXT NOT NULL
        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),
    model_version TEXT,
    schema_version TEXT NOT NULL,
    correctness INTEGER CHECK (correctness IN (0, 1)),
    understanding REAL CHECK (understanding IS NULL OR understanding BETWEEN 0 AND 1),
    application REAL CHECK (application IS NULL OR application BETWEEN 0 AND 1),
    transfer REAL CHECK (transfer IS NULL OR transfer BETWEEN 0 AND 1),
    difficulty REAL CHECK (difficulty IS NULL OR difficulty BETWEEN 0 AND 1),
    hints_used INTEGER NOT NULL DEFAULT 0 CHECK (hints_used >= 0),
    attempts INTEGER NOT NULL DEFAULT 1 CHECK (attempts >= 1)
);

CREATE TABLE IF NOT EXISTS model_versions (
    model_version TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model_name TEXT NOT NULL,
    purpose TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    data_origin TEXT NOT NULL
        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),
    created_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
);

-- V6 schema 2: derived knowledge projection.  This table is intentionally
-- mutable; the evidence lives in assessments / learning_events.
CREATE TABLE IF NOT EXISTS knowledge_states (
    student_id TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE RESTRICT,
    knowledge_id TEXT NOT NULL
        REFERENCES knowledge_points(knowledge_id) ON DELETE RESTRICT,
    mastery REAL NOT NULL CHECK (mastery >= 0 AND mastery <= 1),
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    correct_count INTEGER NOT NULL DEFAULT 0 CHECK (correct_count >= 0),
    error_count INTEGER NOT NULL DEFAULT 0 CHECK (error_count >= 0),
    streak INTEGER NOT NULL DEFAULT 0 CHECK (streak >= 0),
    last_practiced_at TEXT,
    forgetting_rate REAL NOT NULL DEFAULT 0.02
        CHECK (forgetting_rate >= 0 AND forgetting_rate <= 1),
    next_review_at TEXT,
    understanding REAL NOT NULL DEFAULT 0 CHECK (understanding BETWEEN 0 AND 1),
    application REAL NOT NULL DEFAULT 0 CHECK (application BETWEEN 0 AND 1),
    transfer REAL NOT NULL DEFAULT 0 CHECK (transfer BETWEEN 0 AND 1),
    forgetting_level REAL NOT NULL DEFAULT 0 CHECK (forgetting_level BETWEEN 0 AND 1),
    data_origin TEXT NOT NULL
        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (student_id, knowledge_id)
);

CREATE TABLE IF NOT EXISTS analysis_reports (
    report_id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE RESTRICT,
    kind TEXT NOT NULL,
    model_version TEXT,
    data_origin TEXT NOT NULL
        CHECK (data_origin IN ('real', 'simulated', 'inferred', 'self_reported')),
    evidence_hash TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    structured_json TEXT NOT NULL,
    markdown TEXT NOT NULL,
    created_at TEXT NOT NULL,
    schema_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_ledger (
    import_id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE RESTRICT,
    source_kind TEXT NOT NULL,
    source_path TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    report_json TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    UNIQUE (student_id, source_kind, source_sha256)
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_learning_events_student_time
    ON learning_events(student_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_learning_events_student_day
    ON learning_events(student_id, day_index);
CREATE INDEX IF NOT EXISTS idx_learning_events_type
    ON learning_events(student_id, event_type);
CREATE INDEX IF NOT EXISTS idx_state_transitions_student_time
    ON state_transitions(student_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_state_snapshots_student_time
    ON state_snapshots(student_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_assessments_student_time
    ON assessments(student_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_assessments_student_knowledge
    ON assessments(student_id, knowledge_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_assessments_event
    ON assessments(event_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_states_review
    ON knowledge_states(student_id, next_review_at);
CREATE INDEX IF NOT EXISTS idx_analysis_reports_student_time
    ON analysis_reports(student_id, created_at);
CREATE INDEX IF NOT EXISTS idx_import_ledger_student
    ON import_ledger(student_id, source_kind);

CREATE TRIGGER IF NOT EXISTS learning_events_no_update
BEFORE UPDATE ON learning_events
BEGIN
    SELECT RAISE(ABORT, 'learning_events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS learning_events_no_delete
BEFORE DELETE ON learning_events
BEGIN
    SELECT RAISE(ABORT, 'learning_events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS state_transitions_no_update
BEFORE UPDATE ON state_transitions
BEGIN
    SELECT RAISE(ABORT, 'state_transitions are append-only');
END;

CREATE TRIGGER IF NOT EXISTS state_transitions_no_delete
BEFORE DELETE ON state_transitions
BEGIN
    SELECT RAISE(ABORT, 'state_transitions are append-only');
END;

CREATE TRIGGER IF NOT EXISTS state_snapshots_no_update
BEFORE UPDATE ON state_snapshots
BEGIN
    SELECT RAISE(ABORT, 'state_snapshots are append-only');
END;

CREATE TRIGGER IF NOT EXISTS state_snapshots_no_delete
BEFORE DELETE ON state_snapshots
BEGIN
    SELECT RAISE(ABORT, 'state_snapshots are append-only');
END;

CREATE TRIGGER IF NOT EXISTS analysis_reports_no_update
BEFORE UPDATE ON analysis_reports
BEGIN
    SELECT RAISE(ABORT, 'analysis_reports are append-only');
END;

CREATE TRIGGER IF NOT EXISTS analysis_reports_no_delete
BEFORE DELETE ON analysis_reports
BEGIN
    SELECT RAISE(ABORT, 'analysis_reports are append-only');
END;

CREATE TRIGGER IF NOT EXISTS assessments_no_update
BEFORE UPDATE ON assessments
BEGIN
    SELECT RAISE(ABORT, 'assessments are append-only');
END;

CREATE TRIGGER IF NOT EXISTS assessments_no_delete
BEFORE DELETE ON assessments
BEGIN
    SELECT RAISE(ABORT, 'assessments are append-only');
END;

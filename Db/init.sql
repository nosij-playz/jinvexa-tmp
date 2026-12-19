CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_accessed TEXT NOT NULL,
    data JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_created_at ON sessions(created_at DESC);

CREATE TABLE IF NOT EXISTS profiles (
    user_id TEXT PRIMARY KEY,
    profile_data JSONB NOT NULL,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS lessons (
    id SERIAL PRIMARY KEY,
    session_id TEXT NOT NULL,
    topic TEXT,
    phase_title TEXT,
    content TEXT,
    file_path TEXT UNIQUE,
    file_size INTEGER,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_lessons_session_id ON lessons(session_id);

CREATE TABLE IF NOT EXISTS manifests (
    session_id TEXT PRIMARY KEY,
    manifest_data JSONB NOT NULL,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS audio_metadata (
    id SERIAL PRIMARY KEY,
    session_id TEXT NOT NULL,
    topic TEXT,
    gender TEXT,
    file_path TEXT,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_audio_session_id ON audio_metadata(session_id);

CREATE TABLE IF NOT EXISTS course_metadata (
    session_id TEXT PRIMARY KEY,
    course_content JSONB NOT NULL,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS assignments (
    assignment_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    user_id TEXT,
    assignment_data JSONB NOT NULL,
    generated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_assignments_session_id ON assignments(session_id);

CREATE TABLE IF NOT EXISTS results (
    id SERIAL PRIMARY KEY,
    user_id TEXT NOT NULL,
    assignment_id TEXT NOT NULL,
    result_data JSONB NOT NULL,
    evaluated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_results_user_id ON results(user_id);
CREATE INDEX IF NOT EXISTS idx_results_assignment_id ON results(assignment_id);

CREATE TABLE IF NOT EXISTS progress (
    user_id TEXT PRIMARY KEY,
    progress_data JSONB NOT NULL,
    updated_at TEXT
);

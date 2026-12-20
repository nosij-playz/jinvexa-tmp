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

CREATE TABLE IF NOT EXISTS curated_courses (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'General',
    theme_suggestion TEXT NOT NULL DEFAULT 'topic focused',
    start_date TEXT,
    expiry_date TEXT,
    document_path TEXT,
    document_filename TEXT,
    document_content TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending_review',
    is_expired BOOLEAN NOT NULL DEFAULT FALSE,
    doc_quality_status TEXT NOT NULL DEFAULT 'pending',
    doc_quality_score INTEGER,
    doc_quality_report JSONB,
    course_quality_status TEXT NOT NULL DEFAULT 'pending',
    course_quality_score INTEGER,
    course_quality_report JSONB,
    session_id TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_curated_status ON curated_courses(status);
CREATE INDEX IF NOT EXISTS idx_curated_expiry ON curated_courses(expiry_date);

CREATE TABLE IF NOT EXISTS dag_runs (
    id TEXT PRIMARY KEY,
    dag_id TEXT NOT NULL,
    dag_run_id TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT 'batch',
    target_id TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'success',
    result_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    triggered_by TEXT NOT NULL DEFAULT 'airflow',
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_dag_runs_dag_id ON dag_runs(dag_id);
CREATE INDEX IF NOT EXISTS idx_dag_runs_started_at ON dag_runs(started_at DESC);

CREATE TABLE IF NOT EXISTS doc_chunks (
    id SERIAL PRIMARY KEY,
    doc_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    chunk_index INTEGER NOT NULL,
    chunk_text TEXT NOT NULL,
    embedding DOUBLE PRECISION[] NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_doc_id ON doc_chunks(doc_id);

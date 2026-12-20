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
    org_id TEXT,
    doc_version INTEGER NOT NULL DEFAULT 1,
    course_type TEXT,
    audience_type TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_doc_id ON doc_chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_org_id ON doc_chunks(org_id);

-- ==================== ORGANISATION / ENTERPRISE LAYER ====================

CREATE TABLE IF NOT EXISTS organisations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    org_type TEXT NOT NULL DEFAULT 'company',
    domain TEXT NOT NULL DEFAULT '',
    contact_email TEXT NOT NULL DEFAULT '',
    plan TEXT NOT NULL DEFAULT 'standard',
    quota_users INTEGER NOT NULL DEFAULT 500,
    quota_courses INTEGER NOT NULL DEFAULT 100,
    status TEXT NOT NULL DEFAULT 'invited',
    onboarding_token_hash TEXT,
    onboarding_expires_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orgs_status ON organisations(status);

CREATE TABLE IF NOT EXISTS org_units (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    name TEXT NOT NULL,
    parent_unit_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_units_org ON org_units(org_id);

CREATE TABLE IF NOT EXISTS org_memberships (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    username TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    full_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'learner',
    category TEXT NOT NULL DEFAULT 'employee',
    external_id TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    scope_unit_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    scope_group_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_org_members_username ON org_memberships(username);
CREATE INDEX IF NOT EXISTS idx_org_members_org ON org_memberships(org_id);

CREATE TABLE IF NOT EXISTS org_groups (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    audience_type TEXT NOT NULL DEFAULT 'employee',
    unit_id TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_groups_org ON org_groups(org_id);

CREATE TABLE IF NOT EXISTS org_group_members (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    membership_id TEXT NOT NULL,
    added_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_org_group_mem_uniq ON org_group_members(group_id, membership_id);

CREATE TABLE IF NOT EXISTS org_invitations (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    group_id TEXT,
    token_hash TEXT NOT NULL,
    token_prefix TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    audience_type TEXT NOT NULL DEFAULT 'employee',
    required_fields JSONB NOT NULL DEFAULT '["full_name","email","department"]'::jsonb,
    expires_at TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    uses_count INTEGER NOT NULL DEFAULT 0,
    created_by TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_invites_org ON org_invitations(org_id);

CREATE TABLE IF NOT EXISTS org_documents (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'General',
    course_type TEXT NOT NULL DEFAULT 'course',
    audience_type TEXT NOT NULL DEFAULT 'employee',
    doc_version INTEGER NOT NULL DEFAULT 1,
    file_path TEXT,
    filename TEXT,
    content TEXT NOT NULL DEFAULT '',
    doc_quality_status TEXT NOT NULL DEFAULT 'pending',
    doc_quality_score INTEGER,
    doc_quality_report JSONB,
    uploaded_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_docs_org ON org_documents(org_id);

CREATE TABLE IF NOT EXISTS org_courses (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    course_type TEXT NOT NULL DEFAULT 'course',
    audience_type TEXT NOT NULL DEFAULT 'employee',
    target_role TEXT NOT NULL DEFAULT '',
    duration_hours NUMERIC NOT NULL DEFAULT 4,
    level TEXT NOT NULL DEFAULT 'beginner',
    assessment_required BOOLEAN NOT NULL DEFAULT TRUE,
    reference_doc_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    syllabus JSONB NOT NULL DEFAULT '{}'::jsonb,
    citations JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'draft',
    quality_score INTEGER,
    quality_report JSONB,
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_courses_org ON org_courses(org_id);

CREATE TABLE IF NOT EXISTS org_course_assignments (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_value TEXT NOT NULL,
    start_date TEXT,
    end_date TEXT,
    mandatory BOOLEAN NOT NULL DEFAULT TRUE,
    status TEXT NOT NULL DEFAULT 'active',
    assigned_by TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_assign_org ON org_course_assignments(org_id);

CREATE TABLE IF NOT EXISTS learning_events (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    course_id TEXT,
    event_type TEXT NOT NULL,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_address TEXT NOT NULL DEFAULT '',
    device_info TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learn_events_org ON learning_events(org_id);
CREATE INDEX IF NOT EXISTS idx_learn_events_user ON learning_events(user_id);

CREATE TABLE IF NOT EXISTS org_access_tokens (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    label TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    token_prefix TEXT NOT NULL,
    scopes JSONB NOT NULL DEFAULT '["read:all"]'::jsonb,
    expires_at TEXT NOT NULL,
    revoked BOOLEAN NOT NULL DEFAULT FALSE,
    created_by TEXT,
    last_used_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_tokens_org ON org_access_tokens(org_id);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    org_id TEXT,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    actor_name TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL DEFAULT '',
    resource_id TEXT NOT NULL DEFAULT '',
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    source TEXT NOT NULL DEFAULT 'ui',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_org ON audit_logs(org_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at DESC);

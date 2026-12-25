"""PostgreSQL configuration and connection manager backed by HashiCorp Vault."""

from contextlib import contextmanager
import os
import threading
from typing import Any, Dict, Generator, List, Optional

import psycopg2
from psycopg2.pool import ThreadedConnectionPool
from psycopg2.extras import RealDictCursor

from Connectors.vault_client import vault_client

SCHEMA_SQL = """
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
CREATE INDEX IF NOT EXISTS idx_sessions_user_last_accessed ON sessions(user_id, last_accessed DESC);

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
"""


class PostgresConfig:
    """Singleton PostgreSQL connection helper reading credentials from Vault (secret/jinvexa/postgres)."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(PostgresConfig, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._dsn_kwargs: Dict[str, Any] = {}
        self._pool: Optional[ThreadedConnectionPool] = None
        self._pool_slots: Optional[threading.BoundedSemaphore] = None
        self._connected = False
        self._connection_error: Optional[str] = None
        self._connect()

    def _connect(self):
        try:
            creds = vault_client.get_secret("jinvexa/postgres", cache_ttl=0)
            db_host = creds.get("DB_HOST", "db")
            db_port = int(creds.get("DB_PORT", 5432))
            db_name = creds.get("DB_NAME", "jinvexa")
            db_user = creds.get("DB_USER", "jinvexa")
            db_password = creds.get("DB_PASSWORD", "")

            if not db_password:
                self._connection_error = "DB_PASSWORD not found in Vault (secret/jinvexa/postgres)"
                self._connected = False
                print(f"⚠️ Postgres: {self._connection_error}")
                return

            self._dsn_kwargs = {
                "host": db_host,
                "port": db_port,
                "dbname": db_name,
                "user": db_user,
                "password": db_password,
                "connect_timeout": 5,
            }
            pool_max = max(2, min(32, int(os.getenv("JINVEXA_DB_POOL_MAX", "10"))))
            self._pool = ThreadedConnectionPool(
                minconn=1,
                maxconn=pool_max,
                cursor_factory=RealDictCursor,
                **self._dsn_kwargs,
            )
            self._pool_slots = threading.BoundedSemaphore(pool_max)
            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(SCHEMA_SQL)
            self._connected = True
            self._connection_error = None
            print(f"✅ Postgres: Connected to {db_host}:{db_port}/{db_name} (credentials from Vault)!")
        except Exception as exc:
            if self._pool is not None:
                self._pool.closeall()
                self._pool = None
                self._pool_slots = None
            self._connected = False
            self._connection_error = str(exc)
            print(f"⚠️ Postgres: Connection failed - {exc}")

    @contextmanager
    def connection(self) -> Generator[psycopg2.extensions.connection, None, None]:
        if self._pool is None:
            raise psycopg2.OperationalError("PostgreSQL connection pool is not initialized")
        slots = self._pool_slots
        if slots is None or not slots.acquire(timeout=30):
            raise psycopg2.OperationalError("Timed out waiting for an available PostgreSQL connection")
        conn = None
        discard = False
        try:
            for attempt in range(2):
                conn = self._pool.getconn()
                if conn.closed:
                    self._pool.putconn(conn, close=True)
                    conn = None
                    if attempt == 0:
                        continue
                    raise psycopg2.OperationalError("PostgreSQL returned a closed connection")
                try:
                    with conn.cursor() as ping_cur:
                        ping_cur.execute("SELECT 1")
                    conn.rollback()
                    break
                except psycopg2.Error:
                    self._pool.putconn(conn, close=True)
                    conn = None
                    if attempt == 1:
                        raise
            yield conn
            conn.commit()
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    discard = True
            raise
        except BaseException:
            discard = True
            raise
        finally:
            try:
                if conn is not None:
                    if conn.closed:
                        discard = True
                    self._pool.putconn(conn, close=discard)
            finally:
                slots.release()

    def is_connected(self) -> bool:
        if not self._dsn_kwargs:
            return False
        if self._connected:
            return True
        self._connect()
        return self._connected

    def get_connection_error(self) -> Optional[str]:
        return self._connection_error

    def close(self) -> None:
        if self._pool is not None:
            self._pool.closeall()
            self._pool = None
        self._pool_slots = None
        self._connected = False

    def get_table_names(self) -> List[str]:
        if not self.is_connected():
            return []
        try:
            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' ORDER BY table_name"
                    )
                    return [row["table_name"] for row in cur.fetchall()]
        except Exception:
            return []

    def get_connection_info(self) -> Dict[str, Any]:
        return {
            "connected": self.is_connected(),
            "database": self._dsn_kwargs.get("dbname") if self._connected else None,
            "tables": self.get_table_names() if self._connected else [],
            "error": self._connection_error,
        }

    def get_stats(self) -> Dict[str, Any]:
        if not self.is_connected():
            return {"error": "Not connected"}
        stats: Dict[str, Any] = {}
        try:
            with self.connection() as conn:
                with conn.cursor() as cur:
                    for table in self.get_table_names():
                        cur.execute(f"SELECT COUNT(*) AS cnt FROM {table}")
                        stats[table] = int(cur.fetchone()["cnt"])
            return stats
        except Exception as exc:
            return {"error": str(exc)}


postgres_db = PostgresConfig()


def get_connection_status() -> Dict[str, Any]:
    return postgres_db.get_connection_info()


def is_postgres_available() -> bool:
    return postgres_db.is_connected()

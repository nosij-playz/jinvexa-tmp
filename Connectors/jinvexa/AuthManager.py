"""PostgreSQL-backed user authentication manager for Jinvexa."""

import hashlib
from datetime import datetime
from typing import Dict, List, Optional

from psycopg2.extras import Json

from Connectors.jinvexa.db_config import postgres_db


class AuthManager:
    """Manages user authentication in the Postgres `users` table (db container)."""

    def __init__(self):
        self._users: Dict[str, Dict] = {}
        self._current_user_id: Optional[int] = None
        self._connected = postgres_db.is_connected()

        if self._connected:
            print("✅ AuthManager: Connected to Postgres users table")
            self._load_users_from_db()
        else:
            print("⚠️ AuthManager: Postgres not connected. Using fallback in-memory users.")
            self._init_fallback()

    def _hash_password(self, password: str) -> str:
        return hashlib.sha256(password.encode()).hexdigest()

    def _init_fallback(self):
        self._users = {
            "admin": {"user_id": 1, "password_hash": self._hash_password("admin123")},
            "alice": {"user_id": 2, "password_hash": self._hash_password("alice123")},
            "bob": {"user_id": 3, "password_hash": self._hash_password("bob123")},
            "carol": {"user_id": 4, "password_hash": self._hash_password("carol123")},
            "testuser": {"user_id": 5, "password_hash": self._hash_password("test123")},
        }

    def _create_default_users(self):
        default_users = [
            ("admin", "admin123"),
            ("alice", "alice123"),
            ("bob", "bob123"),
            ("carol", "carol123"),
            ("testuser", "test123"),
        ]
        now = datetime.now().isoformat()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                for i, (username, password) in enumerate(default_users, 1):
                    cur.execute(
                        """
                        INSERT INTO users (user_id, username, password_hash, created_at, metadata)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (username) DO NOTHING
                        """,
                        (i, username, self._hash_password(password), now, Json({})),
                    )
        print("✅ AuthManager: Seeded default users in Postgres")

    def _load_users_from_db(self):
        try:
            with postgres_db.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT COUNT(*) AS cnt FROM users")
                    if int(cur.fetchone()["cnt"]) == 0:
                        self._create_default_users()
                    cur.execute("SELECT user_id, username, password_hash, created_at FROM users ORDER BY user_id")
                    for row in cur.fetchall():
                        self._users[row["username"]] = {
                            "user_id": row["user_id"],
                            "password_hash": row["password_hash"],
                            "created_at": row["created_at"],
                        }
            print(f"✅ AuthManager: Loaded {len(self._users)} users from Postgres")
        except Exception as exc:
            print(f"⚠️ AuthManager: Error loading users from Postgres: {exc}")
            self._connected = False
            self._init_fallback()

    def _get_next_user_id(self) -> int:
        if not self._connected:
            return max((u["user_id"] for u in self._users.values()), default=0) + 1
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COALESCE(MAX(user_id), 0) + 1 AS next_id FROM users")
                return int(cur.fetchone()["next_id"])

    def authenticate(self, username: str, password: str) -> Optional[int]:
        if not username or not password:
            return None
        pw_hash = self._hash_password(password)
        if self._connected:
            try:
                with postgres_db.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT user_id, password_hash FROM users WHERE username = %s", (username,))
                        row = cur.fetchone()
                        if row and row["password_hash"] == pw_hash:
                            self._current_user_id = int(row["user_id"])
                            return self._current_user_id
                        return None
            except Exception as exc:
                print(f"⚠️ AuthManager: Postgres auth error: {exc}")

        user_data = self._users.get(username)
        if user_data and user_data.get("password_hash") == pw_hash:
            self._current_user_id = int(user_data["user_id"])
            return self._current_user_id
        return None

    def get_user_id(self, username: str) -> Optional[int]:
        user = self.get_user(username)
        return int(user["user_id"]) if user else None

    def get_username(self, user_id: int) -> Optional[str]:
        user = self.get_user_by_id(user_id)
        return user["username"] if user else None

    def get_user(self, username: str) -> Optional[Dict]:
        if self._connected:
            try:
                with postgres_db.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT user_id, username, created_at, updated_at, metadata FROM users WHERE username = %s",
                            (username,),
                        )
                        row = cur.fetchone()
                        return dict(row) if row else None
            except Exception:
                pass
        data = self._users.get(username)
        return {"user_id": data["user_id"], "username": username} if data else None

    def get_user_by_id(self, user_id: int) -> Optional[Dict]:
        if self._connected:
            try:
                with postgres_db.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT user_id, username, created_at, updated_at, metadata FROM users WHERE user_id = %s",
                            (int(user_id),),
                        )
                        row = cur.fetchone()
                        return dict(row) if row else None
            except Exception:
                pass
        for username, data in self._users.items():
            if int(data["user_id"]) == int(user_id):
                return {"user_id": int(user_id), "username": username}
        return None

    def list_users(self) -> List[Dict]:
        if self._connected:
            try:
                with postgres_db.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT user_id, username, created_at, updated_at, metadata FROM users ORDER BY user_id")
                        return [dict(r) for r in cur.fetchall()]
            except Exception:
                pass
        return [{"user_id": d["user_id"], "username": u} for u, d in self._users.items()]

    def list_usernames(self) -> List[str]:
        return [u["username"] for u in self.list_users() if u.get("username")]

    def add_user(self, username: str, password: str) -> Optional[int]:
        if not username or not password:
            return None
        if self.get_user(username):
            return None
        user_id = self._get_next_user_id()
        pw_hash = self._hash_password(password)
        now = datetime.now().isoformat()
        if self._connected:
            try:
                with postgres_db.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO users (user_id, username, password_hash, created_at, metadata)
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (user_id, username, pw_hash, now, Json({})),
                        )
            except Exception as exc:
                print(f"⚠️ AuthManager: Error adding user in Postgres: {exc}")
                return None
        self._users[username] = {"user_id": user_id, "password_hash": pw_hash, "created_at": now}
        return user_id

    def delete_user(self, username: str) -> bool:
        if not username:
            return False
        if username == "admin" and len(self.list_usernames()) <= 1:
            return False
        if self._connected:
            try:
                with postgres_db.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM users WHERE username = %s", (username,))
                        if cur.rowcount > 0:
                            self._users.pop(username, None)
                            return True
                return False
            except Exception as exc:
                print(f"⚠️ AuthManager: Error deleting user in Postgres: {exc}")
                return False
        return self._users.pop(username, None) is not None

    def change_password(self, username: str, old_password: str, new_password: str) -> bool:
        if not self.authenticate(username, old_password):
            return False
        new_hash = self._hash_password(new_password)
        now = datetime.now().isoformat()
        if self._connected:
            try:
                with postgres_db.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE users SET password_hash = %s, updated_at = %s WHERE username = %s",
                            (new_hash, now, username),
                        )
                        if cur.rowcount > 0:
                            if username in self._users:
                                self._users[username]["password_hash"] = new_hash
                            return True
                return False
            except Exception:
                return False
        if username in self._users:
            self._users[username]["password_hash"] = new_hash
            return True
        return False

    def get_stats(self) -> Dict:
        users = self.list_users()
        return {
            "total_users": len(users),
            "postgres_connected": self._connected,
            "postgres_users": len(users) if self._connected else 0,
        }

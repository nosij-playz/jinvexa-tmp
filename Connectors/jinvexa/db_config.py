# D:\Jinvexa\Config\db_config.py

from pymongo import MongoClient
from pymongo.server_api import ServerApi
from typing import Optional, Dict, Any, List
from Connectors.vault_client import vault_client


class MongoDBConfig:
    """
    MongoDB Configuration and Connection Manager.
    Singleton pattern to ensure single connection instance.
    Reads credentials securely from HashiCorp Vault (no .env files).
    """

    _instance = None
    _client = None
    _db = None
    _connected = False
    _connection_error = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(MongoDBConfig, cls).__new__(cls)
        return cls._instance

    def __init__(self):
        """Initialize MongoDB connection."""
        if self._client is None and not self._connected:
            self._connect()

    def _connect(self):
        """Establish MongoDB connection using credentials stored in Vault."""
        try:
            creds = vault_client.get_secret("jinvexa/mongodb", cache_ttl=0)
            db_user = creds.get("DB_USER")
            db_password = creds.get("DB_PASSWORD")
            db_cluster = creds.get("DB_CLUSTER")
            db_app_name = creds.get("DB_APP_NAME", "Jinvexa")

            if not db_user or not db_password or not db_cluster:
                self._connection_error = "MongoDB credentials not found in Vault (secret/jinvexa/mongodb)"
                self._connected = False
                print(f"⚠️ MongoDB: {self._connection_error}")
                print("   Using JSON storage fallback.")
                return

            if db_password in ("your_password_here", "your_actual_password_here"):
                self._connection_error = "DB_PASSWORD in Vault is still a placeholder"
                self._connected = False
                print(f"⚠️ MongoDB: {self._connection_error}")
                print("   Using JSON storage fallback.")
                return

            uri = f"mongodb+srv://{db_user}:{db_password}@{db_cluster}/?appName={db_app_name}"
            self._client = MongoClient(uri, server_api=ServerApi('1'), serverSelectionTimeoutMS=5000)
            self._client.admin.command('ping')
            self._db = self._client.get_database("jinvexa")

            self._connected = True
            self._connection_error = None
            print("✅ MongoDB: Successfully connected to MongoDB Atlas (credentials from Vault)!")
            self._create_indexes()

        except Exception as e:
            self._connected = False
            self._connection_error = str(e)
            print(f"⚠️ MongoDB: Connection failed - {e}")
            print("   Using JSON storage fallback.")

    def _create_indexes(self):
        """Create necessary indexes for performance."""
        if not self._connected or self._db is None:
            return

        try:
            self._db.users.create_index("username", unique=True)
            self._db.users.create_index("email")

            self._db.sessions.create_index("session_id", unique=True)
            self._db.sessions.create_index("user_id")
            self._db.sessions.create_index("created_at")

            self._db.lessons.create_index("session_id")
            self._db.lessons.create_index("topic")

            self._db.assignments.create_index("assignment_id", unique=True)
            self._db.assignments.create_index("user_id")
            self._db.assignments.create_index("session_id")

            self._db.results.create_index("assignment_id")
            self._db.results.create_index("user_id")

            self._db.progress.create_index("user_id", unique=True)

            self._db.mentoring_conversations.create_index("user_id")
            self._db.mentoring_conversations.create_index("session_id")
            self._db.mentoring_messages.create_index("conversation_id")
            self._db.mentoring_messages.create_index("created_at")

            self._db.knowledge_graph.create_index("session_id")
            self._db.knowledge_graph.create_index("concept_id")

            self._db.user_activity.create_index("user_id")
            self._db.user_activity.create_index("created_at")

            print("✅ MongoDB: Indexes created successfully")

        except Exception as e:
            print(f"⚠️ MongoDB: Index creation warning - {e}")

    @property
    def client(self) -> Optional[MongoClient]:
        return self._client if self._connected else None

    @property
    def db(self):
        if self._connected and self._db is not None:
            return self._db
        return None

    def get_collection(self, collection_name: str):
        if self._connected and self._db is not None:
            return self._db[collection_name]
        return None

    def close(self):
        if self._client:
            self._client.close()
            self._connected = False
            print("MongoDB: Connection closed")

    def is_connected(self) -> bool:
        return self._connected

    def get_connection_error(self) -> Optional[str]:
        return self._connection_error

    def get_connection_info(self) -> Dict[str, Any]:
        collections = []
        if self._connected and self._db is not None:
            try:
                collections = self._db.list_collection_names()
            except Exception:
                pass

        return {
            "connected": self._connected,
            "database": "jinvexa" if self._connected else None,
            "collections": collections if self._connected else [],
            "error": self._connection_error
        }

    def get_collection_names(self) -> List[str]:
        if self._connected and self._db is not None:
            try:
                return self._db.list_collection_names()
            except Exception:
                pass
        return []

    def get_stats(self) -> Dict[str, Any]:
        if not self._connected or self._db is None:
            return {"error": "Not connected"}

        try:
            stats = {}
            for name in self.get_collection_names():
                collection = self._db[name]
                stats[name] = collection.count_documents({})
            return stats
        except Exception:
            return {"error": "Could not get stats"}


mongodb = MongoDBConfig()


def get_db():
    if mongodb.is_connected() and mongodb.db is not None:
        return mongodb.db
    return None


def get_collection(name: str):
    return mongodb.get_collection(name)


def is_mongodb_available() -> bool:
    return mongodb.is_connected()


def close_connection():
    mongodb.close()


def get_connection_status() -> Dict[str, Any]:
    return mongodb.get_connection_info()


def test_connection():
    print("\n" + "=" * 60)
    print("📊 MongoDB Connection Test")
    print("=" * 60)

    status = get_connection_status()

    if status["connected"]:
        print("✅ Status: CONNECTED")
        print(f"   Database: {status['database']}")
        print(f"   Collections: {', '.join(status['collections']) if status['collections'] else 'None'}")
        print("\n📋 Collection Stats:")
        stats = mongodb.get_stats()
        if stats and "error" not in stats:
            for name, count in stats.items():
                print(f"   - {name}: {count} documents")
        else:
            print("   Unable to get stats")
    else:
        print("❌ Status: NOT CONNECTED")
        if status["error"]:
            print(f"   Error: {status['error']}")
        print("\n💡 Ensure Vault has secret/jinvexa/mongodb configured.")

    print("=" * 60 + "\n")
    return status["connected"]


if __name__ == "__main__":
    test_connection()

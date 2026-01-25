"""SQLite-based cache for Scout query results (ADR-021).

This module implements a persistent cache for Agentic RAG queries.
Cache entries are invalidated when source files change (hash mismatch)
or when TTL expires.

Location: .claude/context/rag_cache.db
"""

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional


def _hash_file(file_path: str) -> Optional[str]:
    """Compute SHA256 hash of file contents.

    Args:
        file_path: Path to the file.

    Returns:
        SHA256 hex digest, or None if file doesn't exist.
    """
    try:
        with open(file_path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except FileNotFoundError:
        return None
    except OSError:
        return None


class ScoutCache:
    """SQLite-based persistent cache for Scout query results.

    Cache entries are keyed by query hash. Each entry stores:
    - The response text
    - List of source files that contributed to the response
    - Hash of each source file at cache time
    - Creation timestamp and TTL

    Cache invalidation triggers:
    - File content changed (hash mismatch)
    - TTL expired
    - Manual invalidation

    Example:
        cache = ScoutCache()
        result = cache.get("Find auth functions", ["src/auth.py"])
        if result is None:
            result = scout.query("Find auth functions")
            cache.set("Find auth functions", result, ["src/auth.py"])
    """

    def __init__(self, db_path: str = ".claude/context/rag_cache.db"):
        """Initialize ScoutCache with SQLite backend.

        Args:
            db_path: Path to SQLite database file.
                     Directory will be created if it doesn't exist.
        """
        self.db_path = db_path

        # Ensure directory exists
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(db_path)
        self._init_schema()

    def _init_schema(self) -> None:
        """Create database schema if not exists."""
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS scout_cache (
                query_hash TEXT PRIMARY KEY,
                response TEXT NOT NULL,
                source_files TEXT NOT NULL,
                source_hashes TEXT NOT NULL,
                created_at TEXT NOT NULL,
                ttl_seconds INTEGER DEFAULT 3600
            )
        """)
        self._conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_created ON scout_cache(created_at)
        """)
        self._conn.commit()

    def get(self, query: str, relevant_files: list[str]) -> Optional[str]:
        """Retrieve cached result if files haven't changed.

        Args:
            query: The original query string.
            relevant_files: List of file paths that would be used to answer.

        Returns:
            Cached response string if valid, None if cache miss or invalid.
        """
        query_hash = hashlib.sha256(query.encode()).hexdigest()

        cursor = self._conn.execute(
            "SELECT response, source_hashes, created_at, ttl_seconds "
            "FROM scout_cache WHERE query_hash = ?",
            (query_hash,)
        )
        row = cursor.fetchone()

        if not row:
            return None

        response, source_hashes_json, created_at_str, ttl_seconds = row

        # Check TTL expiration
        created_at = datetime.fromisoformat(created_at_str)
        now = datetime.now()
        if (now - created_at).total_seconds() > ttl_seconds:
            self.invalidate(query_hash)
            return None

        # Validate file hashes
        cached_hashes = json.loads(source_hashes_json)
        for file_path, old_hash in cached_hashes.items():
            current_hash = _hash_file(file_path)
            if current_hash != old_hash:
                self.invalidate(query_hash)
                return None

        return response

    def set(
        self,
        query: str,
        response: str,
        source_files: list[str],
        ttl_seconds: int = 3600
    ) -> None:
        """Cache query result with file hashes.

        Args:
            query: The original query string.
            response: The response to cache.
            source_files: List of file paths used to generate response.
            ttl_seconds: Time-to-live in seconds (default: 1 hour).
        """
        query_hash = hashlib.sha256(query.encode()).hexdigest()
        source_hashes = {f: _hash_file(f) for f in source_files}
        created_at = datetime.now().isoformat()

        self._conn.execute(
            "INSERT OR REPLACE INTO scout_cache "
            "(query_hash, response, source_files, source_hashes, created_at, ttl_seconds) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                query_hash,
                response,
                json.dumps(source_files),
                json.dumps(source_hashes),
                created_at,
                ttl_seconds
            )
        )
        self._conn.commit()

    def invalidate(self, query_hash: str) -> None:
        """Remove specific cache entry.

        Args:
            query_hash: SHA256 hash of the query to invalidate.
        """
        self._conn.execute(
            "DELETE FROM scout_cache WHERE query_hash = ?",
            (query_hash,)
        )
        self._conn.commit()

    def clear(self) -> None:
        """Remove all cache entries."""
        self._conn.execute("DELETE FROM scout_cache")
        self._conn.commit()

    def __del__(self):
        """Close database connection on cleanup."""
        if hasattr(self, '_conn') and self._conn:
            self._conn.close()

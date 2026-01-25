"""Tests for ScoutCache (ADR-021 Recursive Context Strategy Phase 0).

Test coverage:
- Cache hit when files unchanged (same hash)
- Cache miss when file hash changes
- Cache miss for unknown query
- TTL expiration (mock time)
- Ripgrep availability check
- Schema initialization
- Cache invalidation
- Cache clear
"""

import json
import pytest
import sqlite3
import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

# Import will fail until implementation exists - this is expected for TDD
from orchestrator.context.scout_cache import ScoutCache
from orchestrator.preflight import check_ripgrep


@pytest.fixture
def tmp_db_path(tmp_path):
    """Create a temporary database path."""
    db_dir = tmp_path / ".claude" / "context"
    db_dir.mkdir(parents=True)
    return str(db_dir / "rag_cache.db")


@pytest.fixture
def tmp_source_files(tmp_path):
    """Create temporary source files for testing hash invalidation."""
    files = []
    for i in range(3):
        f = tmp_path / f"file_{i}.py"
        f.write_text(f"# Content for file {i}\ndef func_{i}(): pass\n")
        files.append(str(f))
    return files


@pytest.fixture
def cache(tmp_db_path):
    """Create a ScoutCache instance with temp db."""
    return ScoutCache(db_path=tmp_db_path)


class TestScoutCacheSchema:
    """Tests for ScoutCache database schema initialization."""

    def test_schema_creates_table(self, tmp_db_path):
        """ScoutCache should create the scout_cache table on init."""
        cache = ScoutCache(db_path=tmp_db_path)

        # Verify table exists by querying sqlite_master
        conn = sqlite3.connect(tmp_db_path)
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='scout_cache'"
        )
        result = cursor.fetchone()
        conn.close()

        assert result is not None
        assert result[0] == "scout_cache"

    def test_schema_creates_index(self, tmp_db_path):
        """ScoutCache should create index on created_at."""
        cache = ScoutCache(db_path=tmp_db_path)

        conn = sqlite3.connect(tmp_db_path)
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_created'"
        )
        result = cursor.fetchone()
        conn.close()

        assert result is not None
        assert result[0] == "idx_created"

    def test_schema_idempotent(self, tmp_db_path):
        """Creating ScoutCache multiple times should not error."""
        cache1 = ScoutCache(db_path=tmp_db_path)
        cache2 = ScoutCache(db_path=tmp_db_path)  # Should not raise


class TestScoutCacheGet:
    """Tests for ScoutCache.get() method."""

    def test_cache_miss_unknown_query(self, cache):
        """get() should return None for unknown queries."""
        result = cache.get("unknown query", [])
        assert result is None

    def test_cache_hit_files_unchanged(self, cache, tmp_source_files):
        """get() should return cached result when source files unchanged."""
        query = "Find all functions"
        response = "Found: func_0, func_1, func_2"

        # Set the cache
        cache.set(query, response, tmp_source_files)

        # Get should return the cached response
        result = cache.get(query, tmp_source_files)
        assert result == response

    def test_cache_miss_file_hash_changed(self, cache, tmp_source_files):
        """get() should return None when a source file has changed."""
        query = "Find all functions"
        response = "Found: func_0, func_1, func_2"

        # Set the cache
        cache.set(query, response, tmp_source_files)

        # Modify one of the source files
        Path(tmp_source_files[0]).write_text("# Modified content\ndef new_func(): pass\n")

        # Get should return None (cache invalidated by hash mismatch)
        result = cache.get(query, tmp_source_files)
        assert result is None

    def test_cache_miss_file_deleted(self, cache, tmp_source_files):
        """get() should return None when a source file no longer exists."""
        query = "Find all functions"
        response = "Found: func_0, func_1, func_2"

        # Set the cache
        cache.set(query, response, tmp_source_files)

        # Delete one of the source files
        Path(tmp_source_files[0]).unlink()

        # Get should return None (file missing)
        result = cache.get(query, tmp_source_files)
        assert result is None


class TestScoutCacheTTL:
    """Tests for ScoutCache TTL (Time-To-Live) expiration."""

    def test_cache_miss_ttl_expired(self, cache, tmp_source_files):
        """get() should return None when TTL has expired."""
        query = "Find all functions"
        response = "Found: func_0, func_1, func_2"

        # Set the cache
        cache.set(query, response, tmp_source_files)

        # Mock time to be past TTL
        with patch('orchestrator.context.scout_cache.datetime') as mock_dt:
            # Default TTL is 3600 seconds (1 hour)
            mock_dt.now.return_value = datetime.now() + timedelta(seconds=3700)
            mock_dt.fromisoformat = datetime.fromisoformat

            result = cache.get(query, tmp_source_files)
            assert result is None

    def test_cache_hit_within_ttl(self, cache, tmp_source_files):
        """get() should return cached result when within TTL."""
        query = "Find all functions"
        response = "Found: func_0, func_1, func_2"

        # Set the cache with explicit TTL
        cache.set(query, response, tmp_source_files, ttl_seconds=7200)

        # Mock time to be within TTL
        with patch('orchestrator.context.scout_cache.datetime') as mock_dt:
            mock_dt.now.return_value = datetime.now() + timedelta(seconds=3600)
            mock_dt.fromisoformat = datetime.fromisoformat

            result = cache.get(query, tmp_source_files)
            assert result == response


class TestScoutCacheSet:
    """Tests for ScoutCache.set() method."""

    def test_set_stores_query_hash(self, cache, tmp_source_files, tmp_db_path):
        """set() should store query as SHA256 hash."""
        query = "Find all functions"
        response = "Found functions"
        expected_hash = hashlib.sha256(query.encode()).hexdigest()

        cache.set(query, response, tmp_source_files)

        # Verify the hash is stored correctly
        conn = sqlite3.connect(tmp_db_path)
        cursor = conn.execute(
            "SELECT query_hash FROM scout_cache WHERE query_hash = ?",
            (expected_hash,)
        )
        result = cursor.fetchone()
        conn.close()

        assert result is not None
        assert result[0] == expected_hash

    def test_set_stores_source_files_json(self, cache, tmp_source_files, tmp_db_path):
        """set() should store source_files as JSON array."""
        query = "Find all functions"
        response = "Found functions"

        cache.set(query, response, tmp_source_files)

        # Verify source_files is stored as JSON
        conn = sqlite3.connect(tmp_db_path)
        cursor = conn.execute("SELECT source_files FROM scout_cache")
        result = cursor.fetchone()
        conn.close()

        stored_files = json.loads(result[0])
        assert stored_files == tmp_source_files

    def test_set_replaces_existing(self, cache, tmp_source_files):
        """set() should replace existing cache entry for same query."""
        query = "Find all functions"

        cache.set(query, "First response", tmp_source_files)
        cache.set(query, "Second response", tmp_source_files)

        result = cache.get(query, tmp_source_files)
        assert result == "Second response"


class TestScoutCacheInvalidate:
    """Tests for ScoutCache.invalidate() method."""

    def test_invalidate_removes_entry(self, cache, tmp_source_files):
        """invalidate() should remove specific cache entry."""
        query = "Find all functions"
        query_hash = hashlib.sha256(query.encode()).hexdigest()

        cache.set(query, "Response", tmp_source_files)
        cache.invalidate(query_hash)

        result = cache.get(query, tmp_source_files)
        assert result is None

    def test_invalidate_nonexistent_no_error(self, cache):
        """invalidate() should not error for nonexistent entry."""
        cache.invalidate("nonexistent_hash")  # Should not raise


class TestScoutCacheClear:
    """Tests for ScoutCache.clear() method."""

    def test_clear_removes_all_entries(self, cache, tmp_source_files):
        """clear() should remove all cache entries."""
        cache.set("query1", "response1", tmp_source_files)
        cache.set("query2", "response2", tmp_source_files)

        cache.clear()

        assert cache.get("query1", tmp_source_files) is None
        assert cache.get("query2", tmp_source_files) is None


class TestCheckRipgrep:
    """Tests for ripgrep availability check."""

    def test_check_ripgrep_available(self):
        """check_ripgrep() should return True when rg is installed."""
        with patch('shutil.which') as mock_which:
            mock_which.return_value = "/usr/bin/rg"
            assert check_ripgrep() is True
            mock_which.assert_called_once_with("rg")

    def test_check_ripgrep_not_available(self):
        """check_ripgrep() should return False when rg is not installed."""
        with patch('shutil.which') as mock_which:
            mock_which.return_value = None
            assert check_ripgrep() is False
            mock_which.assert_called_once_with("rg")

    def test_check_ripgrep_integration(self):
        """Integration test: check_ripgrep() should work on real system."""
        # This is an integration test - result depends on system
        result = check_ripgrep()
        assert isinstance(result, bool)

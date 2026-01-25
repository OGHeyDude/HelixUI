import pytest
from orchestrator.utils import truncate_logs

def test_short_output_unchanged():
    """Test that output shorter than max_chars is not truncated."""
    output = "Short log output"
    result = truncate_logs(output, max_chars=100)
    assert result == output

def test_long_output_truncated():
    """Test that output longer than max_chars is truncated."""
    head = "HEAD START" + "a" * 500
    middle = "b" * 10000
    tail = "c" * 4000 + "PYTEST SUMMARY"
    output = head + middle + tail
    
    result = truncate_logs(output, max_chars=5000, head_chars=500, tail_chars=4000)
    
    assert len(result) < len(output)
    assert "[...truncated" in result
    assert result.startswith("HEAD START")
    assert result.endswith("PYTEST SUMMARY")

def test_marker_shows_cut_count():
    """Test that the truncation marker displays the correct number of cut characters."""
    output = "A" * 10000
    head_chars = 500
    tail_chars = 4000
    expected_cut = 10000 - head_chars - tail_chars
    
    result = truncate_logs(output, max_chars=5000, head_chars=head_chars, tail_chars=tail_chars)
    
    assert f"[...truncated {expected_cut} chars...]" in result

def test_head_and_tail_preserved():
    """Test that specific lengths of head and tail are preserved as requested."""
    head = "H" * 500
    middle = "M" * 1000
    tail = "T" * 500
    output = head + middle + tail
    
    # max_chars = 1000, head = 200, tail = 300
    result = truncate_logs(output, max_chars=1000, head_chars=200, tail_chars=300)
    
    assert result.startswith("H" * 200)
    assert result.endswith("T" * 300)
    assert "[...truncated 1500 chars...]" in result
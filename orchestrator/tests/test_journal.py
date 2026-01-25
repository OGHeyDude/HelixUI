import pytest
from orchestrator.learning.journal import LearningJournal

def test_journal_starts_empty():
    journal = LearningJournal()
    assert len(journal.get_entries()) == 0

def test_journal_can_add_and_retrieve_entry():
    journal = LearningJournal()
    journal.add_entry(
        topic="TDD",
        content="Learned about the red phase and strict assertions.",
        impact_score=8
    )
    entries = journal.get_entries()
    assert len(entries) == 1
    assert entries[0]["topic"] == "TDD"
    assert entries[0]["content"] == "Learned about the red phase and strict assertions."
    assert entries[0]["impact_score"] == 8
    assert "timestamp" in entries[0]

def test_journal_calculates_total_impact_score():
    journal = LearningJournal()
    journal.add_entry(topic="Python", content="Asyncio", impact_score=5)
    journal.add_entry(topic="Architecture", content="Hexagonal", impact_score=10)
    assert journal.get_total_impact() == 15

def test_journal_generates_impact_report():
    journal = LearningJournal()
    journal.add_entry(topic="Testing", content="Mocking", impact_score=4)
    journal.add_entry(topic="Testing", content="Fixtures", impact_score=6)
    
    report = journal.generate_report()
    assert "Testing" in report
    assert "total_entries: 2" in report
    assert "total_impact: 10" in report

def test_journal_entry_requires_valid_impact_score():
    journal = LearningJournal()
    with pytest.raises(ValueError):
        journal.add_entry(topic="Invalid", content="Bad score", impact_score=-1)
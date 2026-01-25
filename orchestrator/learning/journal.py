from dataclasses import dataclass, asdict, field
from datetime import datetime
from typing import List, Dict, Any

@dataclass(frozen=True)
class JournalEntry:
    """Internal representation of a learning journal entry."""
    topic: str
    content: str
    impact_score: int
    timestamp: datetime = field(default_factory=datetime.now)

class LearningJournal:
    """Learning journal for impact tracking."""

    def __init__(self):
        self._entries: List[JournalEntry] = []

    def add_entry(self, topic: str, content: str, impact_score: int):
        """Add a new learning entry."""
        if impact_score < 0:
            raise ValueError("Impact score must be non-negative.")
        
        self._entries.append(JournalEntry(topic, content, impact_score))

    def get_entries(self) -> List[Dict[str, Any]]:
        """Retrieve all entries as dictionaries."""
        return [asdict(entry) for entry in self._entries]

    def get_total_impact(self) -> int:
        """Calculate the sum of all impact scores."""
        return sum(entry.impact_score for entry in self._entries)

    def generate_report(self) -> str:
        """Generate a summary report of learning impact."""
        topics = sorted({entry.topic for entry in self._entries})
        
        return (
            "Learning Report\n"
            f"Topics: {', '.join(topics)}\n"
            f"total_entries: {len(self._entries)}\n"
            f"total_impact: {self.get_total_impact()}"
        )
import yaml
from pathlib import Path

class LearningConfig:
    """Learning.yaml manager for storing thresholds, patterns, rules, checkpoints, and recommendations."""

    def __init__(self, config_path):
        self.config_path = Path(config_path)
        self.thresholds = {}
        self.patterns = {}
        self.rules = {}
        self.checkpoint = {}
        self.recommendations = []

    def set_threshold(self, key, value):
        self.thresholds[key] = value

    def get_threshold(self, key):
        return self.thresholds.get(key)

    def set_pattern(self, key, value):
        self.patterns[key] = value

    def get_pattern(self, key):
        return self.patterns.get(key)

    def set_rule(self, key, value):
        self.rules[key] = value

    def get_rule(self, key):
        return self.rules.get(key)

    def set_checkpoint(self, value):
        self.checkpoint = value

    def get_checkpoint(self):
        return self.checkpoint
        
    def add_recommendation(self, rec):
        self.recommendations.append(rec)

    def get_recommendations(self):
        return self.recommendations

    def save(self):
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "thresholds": self.thresholds,
            "patterns": self.patterns,
            "rules": self.rules,
            "checkpoint": self.checkpoint,
            "recommendations": self.recommendations
        }
        with self.config_path.open('w') as f:
            yaml.safe_dump(data, f)

    def load(self):
        if not self.config_path.exists():
            return
        with self.config_path.open('r') as f:
            data = yaml.safe_load(f) or {}
            self.thresholds = data.get("thresholds", {})
            self.patterns = data.get("patterns", {})
            self.rules = data.get("rules", {})
            self.checkpoint = data.get("checkpoint", {})
            self.recommendations = data.get("recommendations", [])
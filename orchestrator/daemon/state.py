import json
from pathlib import Path

class StateManager:
    """Manages the persistent state of the orchestrator daemon."""

    def __init__(self, state_path):
        self.state_path = state_path
        self._path = Path(state_path)
        self.activations = {}
        self.execution_state = None

    def set_activation(self, activation_id, data):
        self.activations[activation_id] = data

    def get_activation(self, activation_id):
        return self.activations.get(activation_id)

    def list_activations(self):
        return list(self.activations.keys())

    def remove_activation(self, activation_id):
        self.activations.pop(activation_id, None)

    def get_execution_state(self):
        return self.execution_state

    def set_execution_state(self, **kwargs):
        self.execution_state = kwargs

    def clear(self):
        self.activations = {}
        self.execution_state = None

    def save(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "activations": self.activations,
            "execution_state": self.execution_state
        }
        with self._path.open("w") as f:
            json.dump(data, f, indent=2)

    def load(self):
        if not self._path.is_file():
            self.clear()
            return
        
        try:
            with self._path.open("r") as f:
                data = json.load(f)
                self.activations = data.get("activations", {})
                self.execution_state = data.get("execution_state")
        except (json.JSONDecodeError, OSError):
            self.clear()
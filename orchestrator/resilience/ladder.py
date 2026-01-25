from enum import Enum, auto

class StepType(Enum):
    RETRY = auto()
    SEARCH = auto()
    ASK = auto()
    EXHAUSTED = auto()

class EscalationLadder:
    def __init__(self, max_retries=3, search_enabled=True):
        self.max_retries = max_retries
        self.remaining_retries = max_retries
        self.search_enabled = search_enabled
        
        self._sequence = []
        if self.max_retries > 0:
            self._sequence.append(StepType.RETRY)
        if self.search_enabled:
            self._sequence.append(StepType.SEARCH)
        
        self._sequence.extend([StepType.ASK, StepType.EXHAUSTED])
        self._index = 0

    @property
    def current_step(self):
        return self._sequence[self._index]

    def get_strategy(self):
        return self.current_step

    def fail(self):
        if self.current_step == StepType.RETRY and self.remaining_retries > 0:
            self.remaining_retries -= 1
        elif self._index < len(self._sequence) - 1:
            self._index += 1
from dataclasses import dataclass
from typing import Optional

@dataclass
class VerificationRejection:
    '''Represents a verification rejection to route to DECIDE.'''
    task_id: str
    reason: str
    failed_claims: list[str]
    reality_score: float
    suggested_fix: Optional[str] = None
        
    def to_decide_action(self) -> dict:
        '''Convert to DECIDE state action.'''
        return {
            'action': 'verification_failed',
            'task_id': self.task_id,
            'reason': self.reason,
            'failed_claims': self.failed_claims,
            'reality_score': self.reality_score,
            'suggested_fix': self.suggested_fix,
        }

    def format_for_retry(self) -> str:
        '''Format rejection as feedback for TDD retry.'''
        feedback = [
            f"Verification failed with reality score {self.reality_score:.1f}%",
            f"Reason: {self.reason}",
            "Failed claims:",
        ]
        for claim in self.failed_claims:
            feedback.append(f" - {claim}")
        
        if self.suggested_fix:
            feedback.append(f"Suggested fix: {self.suggested_fix}")
            
        return "\n".join(feedback)


from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Any, List, Dict
from datetime import datetime

class ClaimType(str, Enum):
    FILE_EXISTS = 'file_exists'
    FILE_MODIFIED = 'file_modified'
    LINES_CHANGED = 'lines_changed'
    TEST_PASSES = 'test_passes'
    FUNCTION_EXISTS = 'function_exists'
    ENDPOINT_RETURNS = 'endpoint_returns'
    ENDPOINT_200 = 'endpoint_200'
    ENDPOINT_JSON = 'endpoint_json'

class ClaimStatus(str, Enum):
    VERIFIED = 'verified'
    FAILED = 'failed'
    UNABLE_TO_VERIFY = 'unable_to_verify'

@dataclass
class WitnessArtifact:
    """Proof that verification actually ran."""
    artifact_type: str
    captured_output: str
    command_run: str
    timestamp: datetime
    exit_code: int = 0

    def is_valid(self) -> bool:
        """Reject vague witnesses."""
        invalid_phrases = ["looks good", "appears to", "seems to", "probably"]
        return (
            len(self.captured_output) >= 10 and
            not any(p in self.captured_output.lower() for p in invalid_phrases)
        )

@dataclass
class VerifiableClaim:
    """A claim the agent makes about what it built."""
    claim_type: ClaimType
    description: str
    target: str = ""
    verification: Dict[str, Any] = field(default_factory=dict)
    source: str = ""

@dataclass
class ClaimResult:
    """The result of verifying a single claim."""
    claim: VerifiableClaim
    success: bool
    witness: WitnessArtifact
    error_message: Optional[str] = None

@dataclass
class VerifyResult:
    """The overall result of the verification stage."""
    success: bool
    reality_rate: float
    results: List[ClaimResult]

    @property
    def failed_claims(self) -> List[ClaimResult]:
        """Returns the list of claims that failed verification."""
        return [r for r in self.results if not r.success]

@dataclass
class ClaimSet:
    claims: list[VerifiableClaim]
    source_task: str

    @classmethod
    def from_tdd_result(cls, tdd_result: Any, task_id: str) -> 'ClaimSet':
        '''Extract claims from TDD result.'''
        claims = []
        if hasattr(tdd_result, 'impl_path') and tdd_result.impl_path:
            claims.append(VerifiableClaim(
                claim_type=ClaimType.FILE_EXISTS,
                description=f'Implementation file exists',
                target=str(tdd_result.impl_path),
                verification={"path": str(tdd_result.impl_path)},
                source='tdd'
            ))
        if hasattr(tdd_result, 'test_path') and tdd_result.test_path:
            claims.append(VerifiableClaim(
                claim_type=ClaimType.FILE_EXISTS,
                description=f'Test file exists',
                target=str(tdd_result.test_path),
                verification={"path": str(tdd_result.test_path)},
                source='tdd'
            ))
            claims.append(VerifiableClaim(
                claim_type=ClaimType.TEST_PASSES,
                description=f'Tests pass',
                target=str(tdd_result.test_path),
                verification={"command": f"pytest {tdd_result.test_path}"},
                source='tdd'
            ))
        return cls(claims=claims, source_task=task_id)

    @classmethod
    def from_task_spec(cls, task_spec: Any) -> 'ClaimSet':
        '''Extract claims from task specification.'''
        claims = []
        task_id = 'unknown'

        # Handle None or missing task_spec gracefully
        if task_spec is None:
            return cls(claims=claims, source_task=task_id)

        # Try to get task_id
        try:
            task_id = getattr(task_spec, 'id', None) or 'unknown'
        except Exception:
            pass

        # Extract target files from task spec
        try:
            files = getattr(task_spec, 'files', None) or getattr(task_spec, 'target_file', None)
            if files and isinstance(files, (str, list)):
                if isinstance(files, str):
                    files = [files]
                for f in files:
                    if isinstance(f, str):
                        claims.append(VerifiableClaim(
                            claim_type=ClaimType.FILE_EXISTS,
                            description=f'Task output file exists: {f}',
                            target=str(f),
                            verification={"path": str(f)},
                            source='task_spec'
                        ))
        except Exception:
            pass

        # Extract test file from task spec
        try:
            test_file = getattr(task_spec, 'test_file', None)
            if test_file and isinstance(test_file, str):
                claims.append(VerifiableClaim(
                    claim_type=ClaimType.FILE_EXISTS,
                    description=f'Test file exists: {test_file}',
                    target=str(test_file),
                    verification={"path": str(test_file)},
                    source='task_spec'
                ))
                claims.append(VerifiableClaim(
                    claim_type=ClaimType.TEST_PASSES,
                    description=f'Task tests pass',
                    target=str(test_file),
                    verification={"command": f"pytest {test_file}"},
                    source='task_spec'
                ))
        except Exception:
            pass

        return cls(claims=claims, source_task=task_id)
import subprocess
import json
import logging
import re
from datetime import datetime
from typing import Optional
import httpx
from orchestrator.models.verification import (
    ClaimSet, ClaimResult, WitnessArtifact, VerifiableClaim
)
from orchestrator.verification.checklist import ChecklistGenerator

logger = logging.getLogger(__name__)

HC_PRO_PORT = 2411
HC_PRO_URL = f'http://localhost:{HC_PRO_PORT}/prompt'

class VerifierAgent:
    '''Independent verifier agent using HC-Pro.

    Has SOURCE-IMMUTABLE EXECUTION privileges:
    - Can read files
    - Can run tests and commands
    - CANNOT edit source files
    '''

    def __init__(self, workdir: str = '.'):
        self.workdir = workdir
        self.checklist_generator = ChecklistGenerator()

    def verify_claims(self, claim_set: ClaimSet, timeout: int = 120) -> list[ClaimResult]:
        '''Verify all claims in a ClaimSet.'''
        results = []

        for claim in claim_set.claims:
            result = self._verify_single_claim(claim, timeout)
            results.append(result)

        return results

    def _verify_single_claim(self, claim: VerifiableClaim, timeout: int) -> ClaimResult:
        '''Verify a single claim.'''
        try:
            if claim.claim_type == "file_exists":
                return self._verify_file_exists(claim)
            elif claim.claim_type == "test_passes":
                return self._verify_tests_pass(claim, timeout)
            elif claim.claim_type == "function_exists":
                return self._verify_function_exists(claim)
            elif claim.claim_type == "endpoint_returns":
                return self._verify_endpoint_returns(claim, timeout)
            # Legacy types
            elif claim.claim_type == "endpoint_200":
                return self._verify_endpoint_returns(claim, timeout)
            elif claim.claim_type == "endpoint_json":
                return self._verify_endpoint_returns(claim, timeout)
            else:
                return ClaimResult(
                    claim=claim,
                    success=False,
                    error_message=f'Unknown claim type: {claim.claim_type}'
                )
        except Exception as e:
            return ClaimResult(
                claim=claim,
                success=False,
                error_message=str(e)
            )

    def _verify_file_exists(self, claim: VerifiableClaim) -> ClaimResult:
        '''Verify a file exists.'''
        from pathlib import Path
        target_path = claim.verification.get("path") or claim.description
        target = Path(self.workdir) / target_path

        exists = target.exists()
        witness = WitnessArtifact(
            timestamp=datetime.now(),
            command_run=f'test -f {target_path}',
            captured_output='File exists' if exists else 'File not found',
            artifact_type="file_content" if exists else "stdout"
        )

        return ClaimResult(
            claim=claim,
            success=exists,
            witness=witness
        )

    def _verify_tests_pass(self, claim: VerifiableClaim, timeout: int) -> ClaimResult:
        '''Run tests and verify they pass.'''
        command = claim.verification.get("command") or f"pytest {claim.description}"
        
        # Split command for subprocess if it's a list, otherwise handle string
        cmd_parts = command.split() if isinstance(command, str) else command

        try:
            result = subprocess.run(
                cmd_parts,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=self.workdir
            )

            witness = WitnessArtifact(
                timestamp=datetime.now(),
                command_run=command,
                captured_output=result.stdout + result.stderr,
                artifact_type="stdout"
            )

            return ClaimResult(
                claim=claim,
                success=result.returncode == 0,
                witness=witness
            )
        except Exception as e:
            return ClaimResult(
                claim=claim,
                success=False,
                error_message=str(e)
            )

    def _verify_function_exists(self, claim: VerifiableClaim) -> ClaimResult:
        '''Verify function/class exists in file.'''
        file_path = claim.verification.get("path")
        func_name = claim.verification.get("symbol")
        
        if not file_path or not func_name:
             # Try to parse from description or legacy target?
             # For now, expect structured verification params
             return ClaimResult(claim=claim, success=False,
                             error_message='Missing verification params: path, symbol')

        from pathlib import Path

        content = ''
        try:
            content = (Path(self.workdir) / file_path).read_text()
        except FileNotFoundError:
            return ClaimResult(claim=claim, success=False,
                             error_message=f'File not found: {file_path}')

        # Check for def or class
        pattern = rf'(def|class)\s+{re.escape(func_name)}\s*[\(:]'
        found = bool(re.search(pattern, content))

        witness = WitnessArtifact(
            timestamp=datetime.now(),
            command_run=f'grep -E "(def|class) {func_name}" {file_path}',
            captured_output=f'Found: {func_name}' if found else f'Not found: {func_name}',
            artifact_type="stdout"
        )

        return ClaimResult(
            claim=claim,
            success=found,
            witness=witness
        )

    def _verify_endpoint_returns(self, claim: VerifiableClaim, timeout: int) -> ClaimResult:
        '''Verify endpoint returns expected status.'''
        url = claim.verification.get("url") or claim.description
        expected_status = claim.verification.get("status", 200)
        
        try:
            resp = httpx.get(url, timeout=timeout)
            witness = WitnessArtifact(
                timestamp=datetime.now(),
                command_run=f'curl -s -o /dev/null -w "%{{http_code}}" {url}',
                captured_output=f'HTTP {resp.status_code}\n{resp.text[:500]}',
                artifact_type="http_response"
            )
            return ClaimResult(
                claim=claim,
                success=resp.status_code == expected_status,
                witness=witness
            )
        except Exception as e:
            return ClaimResult(claim=claim, success=False,
                             error_message=str(e))
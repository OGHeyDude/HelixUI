"""LLM Verifier - Uses HC-Pro for intelligent code review.

Implements the 'llm' verification type per ADR-020.
Sends code to HC-Pro proxy for review and parses verdict.
"""

import json
import logging
import requests
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# HC-Pro proxy configuration
HC_PRO_URL = "http://localhost:2411/prompt"
HC_PRO_TIMEOUT = 120  # seconds


@dataclass
class VerificationResult:
    """Result of a verification operation."""
    success: bool
    message: str
    details: Optional[Dict[str, Any]] = None


class LLMVerifier:
    """Uses LLM (HC-Pro) for intelligent verification.

    Sends code, specs, or artifacts to HC-Pro for review.
    Parses structured verdict from response.

    Usage:
        verifier = LLMVerifier()
        result = verifier.verify(
            spec={
                'files': ['src/auth.py'],
                'review_type': 'security',
                'criteria': ['No hardcoded secrets', 'Input validation']
            },
            context={'workdir': '/path/to/project'}
        )
    """

    # Review type prompts
    REVIEW_PROMPTS = {
        'security': """Review the following code for security issues.
Check for:
- Hardcoded secrets or credentials
- SQL injection vulnerabilities
- XSS vulnerabilities
- Insecure deserialization
- Missing input validation
- Insecure cryptography

Respond with a JSON object:
{
  "verdict": "PASS" or "FAIL" or "WARN",
  "issues": [{"severity": "high|medium|low", "description": "..."}],
  "summary": "Brief summary"
}""",

        'quality': """Review the following code for quality.
Check for:
- Code complexity and readability
- Error handling
- Documentation
- Test coverage hints
- Performance concerns
- Code duplication

Respond with a JSON object:
{
  "verdict": "PASS" or "FAIL" or "WARN",
  "issues": [{"severity": "high|medium|low", "description": "..."}],
  "summary": "Brief summary"
}""",

        'architecture': """Review the following code for architectural concerns.
Check for:
- Separation of concerns
- Dependency management
- Interface design
- Coupling and cohesion
- SOLID principles

Respond with a JSON object:
{
  "verdict": "PASS" or "FAIL" or "WARN",
  "issues": [{"severity": "high|medium|low", "description": "..."}],
  "summary": "Brief summary"
}""",

        'custom': """Review the following code against these criteria:
{criteria}

Respond with a JSON object:
{
  "verdict": "PASS" or "FAIL" or "WARN",
  "issues": [{"severity": "high|medium|low", "description": "..."}],
  "summary": "Brief summary"
}""",
    }

    def __init__(
        self,
        proxy_url: str = HC_PRO_URL,
        timeout: int = HC_PRO_TIMEOUT
    ):
        """Initialize the LLM verifier.

        Args:
            proxy_url: URL for HC-Pro proxy
            timeout: Request timeout in seconds
        """
        self.proxy_url = proxy_url
        self.timeout = timeout

    def verify(
        self,
        spec: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None
    ) -> VerificationResult:
        """Run LLM-based verification.

        Args:
            spec: Verification specification containing:
                - files: List of files to review (optional)
                - code: Inline code to review (optional)
                - review_type: Type of review ('security', 'quality', 'architecture', 'custom')
                - criteria: Custom criteria for 'custom' review type (list of strings)
                - prompt: Full custom prompt (overrides review_type)
            context: Optional context with:
                - workdir: Working directory for resolving paths

        Returns:
            VerificationResult with review verdict and findings
        """
        try:
            workdir = Path(context.get('workdir', '.')) if context else Path('.')

            # Check proxy availability
            if not self._check_proxy():
                return VerificationResult(
                    success=False,
                    message="HC-Pro proxy not available at " + self.proxy_url,
                    details={
                        "error_type": "TOOL_UNAVAILABLE",
                        "proxy_url": self.proxy_url,
                        "hint": "Ensure HC-Pro proxy is running on port 2411"
                    }
                )

            # Gather content to review
            content = self._gather_content(spec, workdir)
            if not content:
                return VerificationResult(
                    success=False,
                    message="No content to review (need 'files' or 'code' in spec)",
                    details={"error_type": "MISSING_CONTENT"}
                )

            # Build prompt
            prompt = self._build_prompt(spec, content)

            # Send to HC-Pro
            response = self._call_proxy(prompt, workdir)

            # Parse verdict
            return self._parse_response(response)

        except requests.exceptions.Timeout:
            return VerificationResult(
                success=False,
                message=f"LLM review timed out after {self.timeout}s",
                details={"error_type": "TIMEOUT"}
            )
        except requests.exceptions.ConnectionError as e:
            return VerificationResult(
                success=False,
                message=f"Failed to connect to HC-Pro proxy: {str(e)}",
                details={"error_type": "CONNECTION_ERROR", "proxy_url": self.proxy_url}
            )
        except Exception as e:
            logger.error(f"LLM verification error: {e}")
            return VerificationResult(
                success=False,
                message=f"LLM verification failed: {str(e)}",
                details={"error_type": "EXECUTION_ERROR", "exception": str(e)}
            )

    def _check_proxy(self) -> bool:
        """Check if HC-Pro proxy is available."""
        try:
            # Simple health check - just try to connect
            response = requests.head(
                self.proxy_url.replace('/prompt', ''),
                timeout=5
            )
            return True
        except:
            # Try alternate check - some proxies don't support HEAD
            try:
                response = requests.post(
                    self.proxy_url,
                    json={"prompt": "ping", "workdir": "."},
                    timeout=5
                )
                return True
            except:
                return False

    def _gather_content(self, spec: Dict[str, Any], workdir: Path) -> str:
        """Gather content from files or inline code."""
        content_parts = []

        # Inline code
        if 'code' in spec:
            content_parts.append(f"```\n{spec['code']}\n```")

        # Files
        files = spec.get('files', [])
        for file_pattern in files:
            path = workdir / file_pattern
            if path.exists() and path.is_file():
                try:
                    file_content = path.read_text()
                    content_parts.append(f"### File: {file_pattern}\n```\n{file_content[:5000]}\n```")
                    if len(file_content) > 5000:
                        content_parts.append(f"(truncated, {len(file_content)} chars total)")
                except Exception as e:
                    content_parts.append(f"### File: {file_pattern}\n(Error reading: {e})")
            elif '*' in file_pattern:
                # Glob pattern
                for matched_path in workdir.glob(file_pattern):
                    if matched_path.is_file():
                        try:
                            file_content = matched_path.read_text()
                            rel_path = matched_path.relative_to(workdir)
                            content_parts.append(f"### File: {rel_path}\n```\n{file_content[:3000]}\n```")
                        except:
                            pass

        return '\n\n'.join(content_parts)

    def _build_prompt(self, spec: Dict[str, Any], content: str) -> str:
        """Build the review prompt."""
        # Custom prompt overrides everything
        if 'prompt' in spec:
            return f"{spec['prompt']}\n\nCode to review:\n{content}"

        # Get review type template
        review_type = spec.get('review_type', 'quality')
        template = self.REVIEW_PROMPTS.get(review_type, self.REVIEW_PROMPTS['quality'])

        # Handle custom criteria
        if review_type == 'custom':
            criteria = spec.get('criteria', [])
            criteria_text = '\n'.join(f"- {c}" for c in criteria) if criteria else "General quality review"
            template = template.replace('{criteria}', criteria_text)

        return f"{template}\n\nCode to review:\n{content}"

    def _call_proxy(self, prompt: str, workdir: Path) -> str:
        """Send prompt to HC-Pro proxy."""
        payload = {
            "prompt": prompt,
            "workdir": str(workdir)
        }

        response = requests.post(
            self.proxy_url,
            json=payload,
            timeout=self.timeout
        )

        response.raise_for_status()

        # Handle different response formats
        try:
            data = response.json()
            if isinstance(data, dict):
                return data.get('response', data.get('output', str(data)))
            return str(data)
        except:
            return response.text

    def _parse_response(self, response: str) -> VerificationResult:
        """Parse LLM response into structured verdict."""
        # Try to extract JSON from response
        verdict_data = self._extract_json(response)

        if verdict_data:
            verdict = verdict_data.get('verdict', 'WARN').upper()
            issues = verdict_data.get('issues', [])
            summary = verdict_data.get('summary', 'Review completed')

            # Map verdict to success
            success = verdict in ['PASS', 'WARN']

            # Build message
            if issues:
                issue_lines = []
                for issue in issues[:5]:
                    severity = issue.get('severity', 'medium')
                    desc = issue.get('description', 'Unknown issue')
                    issue_lines.append(f"  [{severity}] {desc}")
                if len(issues) > 5:
                    issue_lines.append(f"  ... and {len(issues) - 5} more issues")
                message = f"LLM Review: {verdict}\n{summary}\n" + '\n'.join(issue_lines)
            else:
                message = f"LLM Review: {verdict}\n{summary}"

            return VerificationResult(
                success=success,
                message=message,
                details={
                    "verdict": verdict,
                    "issues": issues,
                    "summary": summary,
                    "issue_count": len(issues),
                    "high_severity": sum(1 for i in issues if i.get('severity') == 'high'),
                    "medium_severity": sum(1 for i in issues if i.get('severity') == 'medium'),
                    "low_severity": sum(1 for i in issues if i.get('severity') == 'low'),
                }
            )

        # Fallback: try to infer verdict from text
        response_lower = response.lower()
        if 'fail' in response_lower or 'reject' in response_lower or 'critical' in response_lower:
            verdict = 'FAIL'
            success = False
        elif 'pass' in response_lower or 'approv' in response_lower or 'looks good' in response_lower:
            verdict = 'PASS'
            success = True
        else:
            verdict = 'WARN'
            success = True

        return VerificationResult(
            success=success,
            message=f"LLM Review: {verdict}\n{response[:500]}",
            details={
                "verdict": verdict,
                "raw_response": response[:2000],
                "parsed_json": False
            }
        )

    def _extract_json(self, text: str) -> Optional[Dict[str, Any]]:
        """Extract JSON object from text response."""
        import re

        # Try direct JSON parse
        try:
            return json.loads(text)
        except:
            pass

        # Try to find JSON in code blocks
        json_patterns = [
            r'```json\s*(\{.*?\})\s*```',
            r'```\s*(\{.*?\})\s*```',
            r'(\{[^{}]*"verdict"[^{}]*\})',
        ]

        for pattern in json_patterns:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(1))
                except:
                    continue

        return None


def verify_llm(
    spec: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None
) -> VerificationResult:
    """Module-level function for LLM verification.

    Args:
        spec: Verification specification
        context: Optional execution context

    Returns:
        VerificationResult with review verdict
    """
    verifier = LLMVerifier()
    return verifier.verify(spec, context)

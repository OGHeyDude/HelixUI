import json
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional
from dataclasses import dataclass
from orchestrator.models.verification import ClaimResult

logger = logging.getLogger(__name__)

@dataclass
class RealityMetricResult:
    score: float  # 0.0 to 1.0
    total_claims: int
    verified: int
    failed: int
    unable_to_verify: int
    verdict: str  # PASS, WARN, BLOCK

    @property
    def percentage(self) -> float:
        return self.score * 100

class RealityTracker:
    '''Track and persist Reality Metric over time.'''

    PASS_THRESHOLD = 0.95
    WARN_THRESHOLD = 0.80

    def __init__(self, metrics_path: str = '.claude/metrics.json'):
        self.metrics_path = Path(metrics_path)

    def calculate(self, results: list[ClaimResult]) -> RealityMetricResult:
        '''Calculate reality metric from claim results.'''
        if not results:
            return RealityMetricResult(
                score=1.0, total_claims=0, verified=0, failed=0,
                unable_to_verify=0, verdict='PASS'
            )

        verified = sum(1 for r in results if r.success)
        failed = sum(1 for r in results if r.witness is not None and not r.success)
        unable = sum(1 for r in results if r.witness is None and not r.success)

        total = len(results)
        # UNABLE_TO_VERIFY (no witness and not success) counts as 0.5
        score = (verified + (unable * 0.5)) / total

        if score >= self.PASS_THRESHOLD:
            verdict = 'PASS'
        elif score >= self.WARN_THRESHOLD:
            verdict = 'WARN'
        else:
            verdict = 'BLOCK'

        return RealityMetricResult(
            score=score,
            total_claims=total,
            verified=verified,
            failed=failed,
            unable_to_verify=unable,
            verdict=verdict
        )

    def record(self, task_id: str, result: RealityMetricResult) -> None:
        '''Record metric to metrics.json.'''
        self.metrics_path.parent.mkdir(parents=True, exist_ok=True)

        data = {}
        if self.metrics_path.exists():
            try:
                data = json.loads(self.metrics_path.read_text())
            except json.JSONDecodeError:
                data = {}

        if 'reality_metrics' not in data:
            data['reality_metrics'] = []

        data['reality_metrics'].append({
            'task_id': task_id,
            'timestamp': datetime.now().isoformat(),
            'score': result.score,
            'percentage': result.percentage,
            'total_claims': result.total_claims,
            'verified': result.verified,
            'failed': result.failed,
            'unable_to_verify': result.unable_to_verify,
            'verdict': result.verdict,
        })

        self.metrics_path.write_text(json.dumps(data, indent=2))
        logger.info(f'Reality Metric recorded: {task_id} = {result.percentage:.1f}% ({result.verdict})')

    def get_average(self, last_n: int = 10) -> Optional[float]:
        '''Get average reality metric from recent tasks.'''
        if not self.metrics_path.exists():
            return None

        try:
            data = json.loads(self.metrics_path.read_text())
            metrics = data.get('reality_metrics', [])
            if not metrics:
                return None

            recent = metrics[-last_n:]
            return sum(m['score'] for m in recent) / len(recent)
        except (json.JSONDecodeError, KeyError):
            return None
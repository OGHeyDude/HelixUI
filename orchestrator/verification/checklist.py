from orchestrator.models.verification import ClaimSet

class ChecklistGenerator:
    """Generate markdown checklist from claims for verifier."""

    CLAIM_TYPE_TEMPLATES = {
        "file_exists": 'Verify file exists: `{target}`',
        "test_passes": 'Run tests and verify they pass: `{target}`',
        "function_exists": 'Verify function/class exists: `{target}`',
        "endpoint_returns": 'Verify endpoint returns expected status: `{target}`',
    }

    def generate(self, claim_set: ClaimSet) -> str:
        """Generate markdown checklist from claims."""
        lines = [
            f'# Verification Checklist',
            f'Task: {claim_set.source_task}',
            f'',
            f'## Claims to Verify ({len(claim_set.claims)} total)',
            f'',
        ]

        for i, claim in enumerate(claim_set.claims, 1):
            template = self.CLAIM_TYPE_TEMPLATES.get(
                claim.claim_type,
                '{description}'
            )
            
            # Extract target from verification dict if available
            target = ""
            if claim.claim_type == "file_exists":
                target = claim.verification.get("path", "")
            elif claim.claim_type == "test_passes":
                target = claim.verification.get("command", "")
            elif claim.claim_type == "function_exists":
                target = f'{claim.verification.get("path", "")}:{claim.verification.get("symbol", "")}'
            elif claim.claim_type == "endpoint_returns":
                target = claim.verification.get("url", "")

            description = template.format(
                target=target,
                description=claim.description
            )
            lines.append(f'- [ ] **{i}.** {description}')
            
            # Show verification parameters
            if claim.verification:
                for k, v in claim.verification.items():
                    lines.append(f'  - {k.capitalize()}: `{v}`')
            
            lines.append('')

        lines.extend([
            '## Instructions',
            '1. For each claim, run the verification command',
            '2. Mark VERIFIED if claim is true',
            '3. Mark FAILED if claim is false',
            '4. Mark UNABLE_TO_VERIFY if you cannot determine',
            '5. Provide witness artifact (command output) for each',
        ])

        return '\n'.join(lines)
"""
CLI interface for doc-test execution.

Provides command-line access to extract and run doc-tests from wiki pages.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from orchestrator.wiki.doctest.extractor import (
    extract_from_directory,
    count_blocks_by_language,
)
from orchestrator.wiki.doctest.runner import run_wiki_doctests
from orchestrator.wiki.doctest.models import DocTestStatus


def cmd_extract(args: argparse.Namespace) -> int:
    """Extract and list code blocks from wiki."""
    wiki_root = Path(args.wiki_root)

    if not wiki_root.exists():
        print(f"Error: Wiki root not found: {wiki_root}", file=sys.stderr)
        return 1

    blocks_by_file = extract_from_directory(
        wiki_root,
        archetype_filter=args.archetype,
        language_filter=args.language,
        executable_only=not args.all,
    )

    total_blocks = sum(len(blocks) for blocks in blocks_by_file.values())
    total_files = len(blocks_by_file)

    if args.json:
        output = {
            "files": total_files,
            "blocks": total_blocks,
            "by_file": {
                path: [
                    {
                        "language": b.language.value,
                        "line": b.line_number,
                        "executable": b.is_executable,
                        "skip": b.skip_reason,
                    }
                    for b in blocks
                ]
                for path, blocks in blocks_by_file.items()
            },
        }
        print(json.dumps(output, indent=2))
    else:
        print(f"Found {total_blocks} code blocks in {total_files} files")
        print()

        # Count by language
        all_blocks = []
        for blocks in blocks_by_file.values():
            all_blocks.extend(blocks)

        counts = count_blocks_by_language(all_blocks)
        print("By language:")
        for lang, count in sorted(counts.items(), key=lambda x: -x[1]):
            print(f"  {lang}: {count}")

        if args.verbose:
            print()
            print("Files with executable blocks:")
            for path, blocks in sorted(blocks_by_file.items()):
                exec_blocks = [b for b in blocks if not b.should_skip]
                if exec_blocks:
                    print(f"  {path}: {len(exec_blocks)} executable")

    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Run doc-tests and report results."""
    wiki_root = Path(args.wiki_root)

    if not wiki_root.exists():
        print(f"Error: Wiki root not found: {wiki_root}", file=sys.stderr)
        return 1

    print(f"Running doc-tests from {wiki_root}...")
    print()

    report = run_wiki_doctests(
        wiki_root,
        archetype_filter=args.archetype,
        language_filter=args.language,
        timeout=args.timeout,
        stop_on_first_failure=args.fail_fast,
    )

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.to_markdown())

    # Write report to file if requested
    if args.output:
        output_path = Path(args.output)
        if args.json:
            output_path.write_text(json.dumps(report.to_dict(), indent=2))
        else:
            output_path.write_text(report.to_markdown())
        print(f"\nReport written to: {output_path}")

    # Return non-zero if any tests failed
    if not report.all_passed:
        return 1

    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    """Validate a single file's code blocks without execution."""
    file_path = Path(args.file)

    if not file_path.exists():
        print(f"Error: File not found: {file_path}", file=sys.stderr)
        return 1

    from orchestrator.wiki.doctest.extractor import extract_from_file

    blocks = extract_from_file(file_path)

    if not blocks:
        print(f"No code blocks found in {file_path}")
        return 0

    print(f"Found {len(blocks)} code blocks in {file_path}")
    print()

    for i, block in enumerate(blocks):
        status = "SKIP" if block.should_skip else "EXEC"
        reason = f" ({block.skip_reason})" if block.skip_reason else ""
        print(f"  [{i+1}] Line {block.line_number}: {block.language.value} [{status}]{reason}")

    executable = [b for b in blocks if not b.should_skip]
    print()
    print(f"Executable blocks: {len(executable)}/{len(blocks)}")

    return 0


def main(argv: Optional[list[str]] = None) -> int:
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Doc-test extraction and execution for wiki pages",
        prog="doctest",
    )

    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    # Extract command
    extract_parser = subparsers.add_parser(
        "extract",
        help="Extract and list code blocks from wiki",
    )
    extract_parser.add_argument(
        "wiki_root",
        help="Path to wiki root directory",
    )
    extract_parser.add_argument(
        "--archetype",
        help="Filter by page archetype (recipe, reference, etc.)",
    )
    extract_parser.add_argument(
        "--language",
        help="Filter by code language (python, bash, etc.)",
    )
    extract_parser.add_argument(
        "--all",
        action="store_true",
        help="Include non-executable blocks",
    )
    extract_parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON",
    )
    extract_parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Verbose output",
    )

    # Run command
    run_parser = subparsers.add_parser(
        "run",
        help="Run doc-tests and report results",
    )
    run_parser.add_argument(
        "wiki_root",
        help="Path to wiki root directory",
    )
    run_parser.add_argument(
        "--archetype",
        help="Filter by page archetype",
    )
    run_parser.add_argument(
        "--language",
        help="Filter by code language",
    )
    run_parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Timeout per block in seconds (default: 30)",
    )
    run_parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop on first failure",
    )
    run_parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON",
    )
    run_parser.add_argument(
        "-o", "--output",
        help="Write report to file",
    )

    # Validate command
    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate a single file without execution",
    )
    validate_parser.add_argument(
        "file",
        help="Path to markdown file",
    )

    args = parser.parse_args(argv)

    if args.command == "extract":
        return cmd_extract(args)
    elif args.command == "run":
        return cmd_run(args)
    elif args.command == "validate":
        return cmd_validate(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())

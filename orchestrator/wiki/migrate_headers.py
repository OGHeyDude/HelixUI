"""Batch migration script for adding YAML headers to wiki pages.

Migrates wiki pages from legacy blockquote format to YAML frontmatter
as required by ADR-016.
"""

import argparse
from datetime import date
from pathlib import Path
from typing import Optional

from orchestrator.wiki.header_generator import (
    add_header_to_content,
    classify_archetype,
    extract_title_from_content,
    find_related_files,
    generate_header,
)
from orchestrator.wiki.coverage_scanner import compute_source_hash
from orchestrator.wiki.header_parser import (
    get_content_without_header,
    has_legacy_header,
    parse_header,
)
from orchestrator.wiki.models import WikiArchetype, WikiHeader


def migrate_single_page(
    file_path: Path,
    id_counter: int,
    dry_run: bool = True,
    output_dir: Optional[Path] = None,
) -> dict:
    """Migrate a single wiki page to YAML header format.

    Args:
        file_path: Path to the wiki markdown file.
        id_counter: Counter for unique ID generation.
        dry_run: If True, don't write changes.
        output_dir: If provided, write to this directory instead of in-place.

    Returns:
        Migration result dict with status and details.
    """
    result = {
        "file": str(file_path),
        "status": "unchanged",
        "archetype": None,
        "title": None,
        "id": None,
    }

    try:
        content = file_path.read_text(encoding="utf-8")
    except Exception as e:
        result["status"] = "error"
        result["error"] = str(e)
        return result

    # Check if already has YAML header
    existing_header = parse_header(content)
    if existing_header:
        result["status"] = "already_migrated"
        result["archetype"] = existing_header.archetype.value
        result["title"] = existing_header.title
        result["id"] = existing_header.id
        return result

    # Calculate relative path for archetype classification
    rel_path = str(file_path)
    if "wiki/" in rel_path:
        rel_path = rel_path.split("wiki/", 1)[1]

    # Extract title from content
    body = get_content_without_header(content)
    title = extract_title_from_content(body)

    # Find related files from content
    related_files = find_related_files(rel_path, body)

    # Compute source hash if we have related files
    source_hash = None
    if related_files:
        base_path = file_path.parent
        while not (base_path / "orchestrator").exists() and base_path.parent != base_path:
            base_path = base_path.parent
        if (base_path / "orchestrator").exists():
            try:
                from orchestrator.wiki.coverage_scanner import compute_source_hash as csh
                source_hash = csh(related_files, base_path)
            except Exception:
                pass

    # Generate header
    header = generate_header(
        wiki_path=rel_path,
        title=title,
        related_files=related_files,
        content=body,
        id_counter=id_counter,
        source_hash=source_hash,
    )

    # Add header to content
    new_content = add_header_to_content(header, content)

    result["status"] = "migrated"
    result["archetype"] = header.archetype.value
    result["title"] = header.title
    result["id"] = header.id
    result["related_files"] = related_files

    if not dry_run:
        if output_dir:
            # Write to output directory
            out_path = output_dir / file_path.name
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(new_content, encoding="utf-8")
            result["output_path"] = str(out_path)
        else:
            # Write in-place
            file_path.write_text(new_content, encoding="utf-8")

    return result


def migrate_wiki(
    wiki_root: Path,
    dry_run: bool = True,
    output_dir: Optional[Path] = None,
    archetype_filter: Optional[WikiArchetype] = None,
) -> dict:
    """Migrate all wiki pages to YAML header format.

    Args:
        wiki_root: Root directory of wiki.
        dry_run: If True, don't write changes.
        output_dir: If provided, write to this directory.
        archetype_filter: Only migrate pages of this archetype.

    Returns:
        Migration summary dict.
    """
    summary = {
        "total": 0,
        "migrated": 0,
        "already_migrated": 0,
        "unchanged": 0,
        "errors": 0,
        "pages": [],
    }

    # Find all markdown files
    md_files = sorted(wiki_root.rglob("*.md"))

    id_counter = 1

    for md_file in md_files:
        # Skip archive/legacy
        if "/archive/" in str(md_file) or "/legacy/" in str(md_file):
            continue

        summary["total"] += 1

        # Determine expected archetype
        rel_path = str(md_file)
        if "wiki/" in rel_path:
            rel_path = rel_path.split("wiki/", 1)[1]

        expected_archetype = classify_archetype(rel_path)

        # Apply filter if specified
        if archetype_filter and expected_archetype != archetype_filter:
            continue

        result = migrate_single_page(md_file, id_counter, dry_run, output_dir)
        summary["pages"].append(result)

        if result["status"] == "migrated":
            summary["migrated"] += 1
            id_counter += 1
        elif result["status"] == "already_migrated":
            summary["already_migrated"] += 1
        elif result["status"] == "error":
            summary["errors"] += 1
        else:
            summary["unchanged"] += 1

    return summary


def print_migration_report(summary: dict) -> None:
    """Print a formatted migration report."""
    print("\n" + "=" * 60)
    print("WIKI HEADER MIGRATION REPORT")
    print("=" * 60)
    print(f"\nTotal pages scanned: {summary['total']}")
    print(f"Pages migrated: {summary['migrated']}")
    print(f"Already migrated: {summary['already_migrated']}")
    print(f"Errors: {summary['errors']}")

    if summary["migrated"] > 0:
        print("\n--- Migrated Pages ---")
        for page in summary["pages"]:
            if page["status"] == "migrated":
                print(f"  {page['id']} | {page['archetype']:12} | {page['title']}")

    if summary["errors"] > 0:
        print("\n--- Errors ---")
        for page in summary["pages"]:
            if page["status"] == "error":
                print(f"  {page['file']}: {page.get('error', 'Unknown error')}")


def main():
    """CLI entry point for migration script."""
    parser = argparse.ArgumentParser(
        description="Migrate wiki pages to YAML frontmatter format"
    )
    parser.add_argument(
        "--wiki-root",
        type=Path,
        default=Path("wiki"),
        help="Root directory of wiki",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Preview changes without writing (default: True)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply changes (opposite of --dry-run)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Write migrated files to this directory instead of in-place",
    )
    parser.add_argument(
        "--archetype",
        choices=["architecture", "recipe", "reference", "concept"],
        help="Only migrate pages of this archetype",
    )

    args = parser.parse_args()

    dry_run = not args.apply
    archetype = WikiArchetype(args.archetype) if args.archetype else None

    print(f"Wiki root: {args.wiki_root}")
    print(f"Mode: {'DRY RUN' if dry_run else 'APPLY CHANGES'}")
    if args.output_dir:
        print(f"Output directory: {args.output_dir}")
    if archetype:
        print(f"Archetype filter: {archetype.value}")

    summary = migrate_wiki(
        wiki_root=args.wiki_root,
        dry_run=dry_run,
        output_dir=args.output_dir,
        archetype_filter=archetype,
    )

    print_migration_report(summary)

    if dry_run and summary["migrated"] > 0:
        print("\n[DRY RUN] No changes written. Use --apply to migrate.")


if __name__ == "__main__":
    main()

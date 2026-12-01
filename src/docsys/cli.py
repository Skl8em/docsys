"""The `docsys` command line."""

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__, exitcodes
from .checks.hashes import is_frozen
from .config import Config, ConfigError, load_config
from .documents import DocumentsError, documents, excluded, exclusions
from .rename import RenameError, rename
from .runner import run
from .seal import SealOutcome, seal_text, sealed_text
from .slugify import SlugifyError, slugify
from .ulid import at_to_ms, new_ulid
from .workspace import WorkspaceError, resolve_workspace
from .yaml_frontmatter import parse


class Arguments(argparse.Namespace):
    """The parsed command line, typed: argparse fills these attributes."""

    command: str = ""
    workspace: str | None = None
    documents: bool = False
    at: str | None = None
    order: int | None = None
    slug: str | None = None
    paths: Sequence[str] = ()
    frozen: bool = False
    reseal: bool = False
    print_only: bool = False
    old: str = ""
    new: str = ""
    dry_run: bool = False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docsys", description=__doc__)
    parser.add_argument("--version", action="version", version=f"docsys {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="run the checks docsys.yaml configures")
    check.add_argument(
        "--workspace",
        help="the project root holding docsys.yaml (default: the nearest one above the current directory)",
    )
    report = commands.add_parser("report", help="list the scope's exclusions, with their reasons and counts")
    report.add_argument(
        "--workspace",
        help="the project root holding docsys.yaml (default: the nearest one above the current directory)",
    )
    report.add_argument(
        "--documents",
        action="store_true",
        help="also list each excluded document, with the exclusion that took it out",
    )
    mint = commands.add_parser("id", help="print a new ULID; it needs no workspace")
    when = mint.add_mutually_exclusive_group()
    when.add_argument("--at", help="chronological: an ISO date or date-time (UTC) for the timestamp")
    when.add_argument("--order", type=int, help="ordinal: a controlled sort key, for re-orderable records")
    mint.add_argument("--slug", help="print <ulid>-<slug>, a filename stem")
    seal = commands.add_parser(
        "seal", help="write a frozen record's `hash:` seal, in the fixity check's canonical form"
    )
    seal.add_argument("paths", nargs="*", metavar="PATH", help="the documents to seal")
    seal.add_argument("--frozen", action="store_true", help="seal every frozen record of the scope, instead of PATHs")
    seal.add_argument("--reseal", action="store_true", help="replace a seal whose record changed (a deliberate act)")
    seal.add_argument("--print", dest="print_only", action="store_true", help="print each seal, write nothing")
    seal.add_argument("--workspace", help="the project root holding docsys.yaml, read by --frozen")
    move = commands.add_parser("rename", help="move a file or folder and rewrite every relative link to it")
    move.add_argument("old", metavar="OLD", help="the file or folder to move")
    move.add_argument("new", metavar="NEW", help="where it goes; it must not exist")
    move.add_argument("--dry-run", action="store_true", help="report what would be moved and rewritten, change nothing")
    move.add_argument("--workspace", help="the project root holding docsys.yaml (default: the nearest above here)")
    name = commands.add_parser(
        "slugify", help="rename each document that declares a slug to <slug>.md, links following"
    )
    name.add_argument("--dry-run", action="store_true", help="list the renames, make none")
    name.add_argument("--workspace", help="the project root holding docsys.yaml (default: the nearest above here)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv, namespace=Arguments())
    if args.command == "id":
        return _id(args)
    if args.command == "seal" and not args.frozen:
        return _seal(args, [Path(path) for path in args.paths])
    try:
        workspace = resolve_workspace(start=os.getcwd(), explicit=args.workspace)
    except WorkspaceError as exc:
        print(f"docsys: {exc}", file=sys.stderr)
        return exitcodes.ERROR
    print(f"docsys {__version__}: workspace {workspace}", file=sys.stderr)
    try:
        config = load_config(workspace)
        if args.command == "seal":
            return _seal(args, [workspace / path for path in documents(workspace, config["scope"])])
        if args.command == "slugify":
            return _slugify(workspace, config, args)
        if args.command == "rename":
            return _rename(workspace, config, args)
        if args.command == "report":
            return _report(workspace, config, args.documents)
        report = run(workspace, config)
    except (ConfigError, DocumentsError, RenameError, SlugifyError) as exc:
        print(f"docsys: {exc}", file=sys.stderr)
        return exitcodes.ERROR
    for finding in report.errors:
        print(finding)
    if report.warnings:
        print(f"warnings ({len(report.warnings)}), reported without failing the run:")
        for finding in report.warnings:
            print(f"  {finding}")
    for name, output in report.tool_outputs:
        print(f"=== {name} ===")
        print(output, end="" if output.endswith("\n") or not output else "\n")
    counts = f"{_count(len(report.errors), 'error')}, {_count(len(report.warnings), 'warning')}"
    if report.errors:
        print(f"docsys check failed: {counts}")
        return exitcodes.FINDINGS
    print(f"docsys check passed: {counts}")
    return exitcodes.OK


def _id(args: Arguments) -> int:
    try:
        ulid = new_ulid(ts_ms=None if args.at is None else at_to_ms(args.at), order=args.order)
    except ValueError as exc:
        print(f"docsys: {exc}", file=sys.stderr)
        return exitcodes.ERROR
    # An empty slug is no slug.
    print(ulid if args.slug is None or args.slug == "" else f"{ulid}-{args.slug}")
    return exitcodes.OK


def _seal(args: Arguments, paths: list[Path]) -> int:
    """Seal, or with --print show the seal of, each of `paths`. With --frozen the
    paths are the scope's documents and only the frozen ones are considered."""
    if args.frozen == bool(args.paths):
        print("docsys: give the documents to seal, or --frozen, not both nor neither", file=sys.stderr)
        return exitcodes.ERROR
    considered = 0
    refused = 0
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
            if args.frozen:
                parsed = parse(text)
                if parsed is None or not is_frozen(parsed):
                    continue
            considered += 1
            if args.print_only:
                print(f"{seal_text(text)}  {path}")
                continue
            result = sealed_text(text, reseal=args.reseal)
        except (OSError, ValueError) as exc:  # FrontmatterError is a ValueError
            print(f"docsys: {path}: {exc}", file=sys.stderr)
            return exitcodes.ERROR
        if result.outcome is SealOutcome.REFUSED:
            refused += 1
            print(
                f"{result.outcome.value:10}  {path}"
                f" — fix: revert it, or seal deliberately with `docsys seal --reseal {path}`"
            )
            continue
        if result.text != text:
            path.write_text(result.text, encoding="utf-8", newline="")
        print(f"{result.outcome.value:10}  {path}")
    if not args.print_only:
        print(f"\n{_count(considered, 'record')} considered.")
    return exitcodes.FINDINGS if refused else exitcodes.OK


def _within(workspace: Path, given: str) -> str:
    """`given`, read from the current directory, as a path from the workspace root."""
    absolute = Path(os.path.abspath(given))
    return os.path.relpath(absolute.parent.resolve() / absolute.name, workspace)


def _rename(workspace: Path, config: Config, args: Arguments) -> int:
    result = rename(
        workspace, config["scope"], _within(workspace, args.old), _within(workspace, args.new), dry_run=args.dry_run
    )
    links = _count(sum(result.rewritten.values()), "link")
    changed = _count(len(result.rewritten), "file")
    prefix = "[dry-run] " if args.dry_run else ""
    print(f"{prefix}moved {result.old} -> {result.new}; rewrote {links} in {changed}")
    for path in result.stale_seals:
        print(f"{path}: carries a seal its rewritten links no longer match — fix: `docsys seal --reseal {path}`")
    return exitcodes.OK


def _slugify(workspace: Path, config: Config, args: Arguments) -> int:
    result = slugify(workspace, config["scope"], dry_run=args.dry_run)
    prefix = "[dry-run] " if args.dry_run else ""
    for old, new in result.renamed:
        print(f"{prefix}{old} -> {new}")
    for path in result.stale_seals:
        print(f"{path}: carries a seal its rewritten links no longer match — fix: `docsys seal --reseal {path}`")
    for path, why in result.skipped:
        print(f"{path}: skipped, {why}")
    if not result.renamed:
        print("nothing to do — every slugged document is named after its slug.")
    else:
        print(f"\n{_count(len(result.renamed), 'document')} {'to rename' if args.dry_run else 'renamed'}.")
    return exitcodes.FINDINGS if result.skipped else exitcodes.OK


def _report(workspace: Path, config: Config, listing: bool) -> int:
    for item in exclusions(workspace, config["scope"]):
        print(f"{item.pattern}: {item.reason} ({_count(item.count, 'document')})")
    left_out = excluded(workspace, config["scope"])
    if listing:
        for document in left_out:
            print(f"{document.path}: {document.reason} (excluded by `{document.pattern}`)")
    in_scope = len(documents(workspace, config["scope"]))
    count = f"{len(left_out)} {'document' if len(left_out) == 1 else 'documents'} excluded"
    print(f"{count if left_out else 'no document is excluded'}, {in_scope} in scope")
    return exitcodes.OK


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"

#!/usr/bin/env python3
"""Terminal shortcuts for a project's Hermes-Index.

``ohb`` stands for "Open H_Index Bash". It operates on the existing
``h_index.md`` only; it never creates a new index. All ID maintenance still
belongs to ``h_index.py``.

Commands:

    ohb open                    print the index
    ohb open --path             print the absolute index path
    ohb move <directory>        move the index into another directory
    ohb delete [--yes]          delete the index after confirmation
    ohb visibility visible      clear the OS hidden attribute
    ohb visibility invisible    set the OS hidden attribute again
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from typing import Optional, Sequence, Tuple

import h_index

VERSION = "1.1.0"


def _locate(args: argparse.Namespace) -> Tuple[Path, Path]:
    root = h_index.find_project_root(override=getattr(args, "root", None))
    index_path = root / h_index.INDEX_FILENAME
    if not index_path.is_file():
        raise h_index.HIndexError(
            f"{h_index.INDEX_FILENAME} not found in {root}; run 'init' first"
        )
    return root, index_path


def _is_within(root: Path, candidate: Path) -> bool:
    root_key = os.path.normcase(str(root.resolve()))
    candidate_key = os.path.normcase(str(candidate.resolve(strict=False)))
    try:
        return os.path.commonpath([root_key, candidate_key]) == root_key
    except ValueError:
        return False


def _destination_directory(raw: str) -> Path:
    destination = Path(raw).expanduser()
    if not destination.is_absolute():
        destination = Path.cwd() / destination
    destination = destination.resolve(strict=False)
    if destination.exists() and not destination.is_dir():
        raise h_index.HIndexError(
            f"destination is not a directory: {destination}"
        )
    return destination


def _refresh_git(path_root: Path, index_path: Path) -> None:
    try:
        h_index.apply_git_exclude(path_root, index_path)
    except OSError as exc:
        print(f"warning: cannot update Git exclude: {exc}", file=sys.stderr)


def cmd_open(args: argparse.Namespace) -> int:
    _root, index_path = _locate(args)
    if args.path:
        print(index_path)
        return 0
    text = index_path.read_text(encoding="utf-8")
    sys.stdout.write(text)
    if text and not text.endswith("\n"):
        sys.stdout.write("\n")
    return 0


def cmd_move(args: argparse.Namespace) -> int:
    root, index_path = _locate(args)
    destination = _destination_directory(args.destination)
    if _is_within(root, destination):
        raise h_index.HIndexError(
            "refusing to move the index inside its own project; "
            "choose a directory outside the project root"
        )

    target = destination / h_index.INDEX_FILENAME
    if target.exists():
        raise h_index.HIndexError(f"destination already contains an index: {target}")

    was_hidden = h_index.is_hidden(index_path)
    with h_index.ProjectLock(root):
        if not index_path.is_file():
            raise h_index.HIndexError(
                f"{h_index.INDEX_FILENAME} disappeared while waiting for the lock"
            )
        try:
            destination.mkdir(parents=True, exist_ok=True)
            shutil.move(str(index_path), str(target))
        except OSError as exc:
            raise h_index.HIndexError(
                f"cannot move {index_path} to {target}: {exc}"
            ) from exc

    if was_hidden:
        h_index.apply_hidden(target)
    else:
        h_index.clear_hidden(target)

    try:
        h_index.remove_git_exclude(root, index_path)
    except OSError as exc:
        print(f"warning: cannot clean the old Git exclude: {exc}", file=sys.stderr)
    _refresh_git(destination, target)

    print(f"Moved {h_index.INDEX_FILENAME} to: {target}")
    print(f"Hidden: {h_index._hidden_label(target)}")
    print(f"Git: {h_index._git_label(destination, target)}")
    return 0


def _confirmed(index_path: Path, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        raise h_index.HIndexError(
            "refusing to delete without confirmation; rerun with --yes"
        )
    answer = input(f"Delete {index_path}? [y/N] ")
    return answer.strip().casefold() in ("y", "yes")


def cmd_delete(args: argparse.Namespace) -> int:
    root, index_path = _locate(args)
    if not _confirmed(index_path, args.yes):
        print("Aborted.")
        return 1

    with h_index.ProjectLock(root):
        if not index_path.is_file():
            raise h_index.HIndexError(
                f"{h_index.INDEX_FILENAME} disappeared while waiting for the lock"
            )
        try:
            h_index.clear_hidden(index_path)
            index_path.unlink()
        except OSError as exc:
            raise h_index.HIndexError(f"cannot delete {index_path}: {exc}") from exc

    try:
        h_index.remove_git_exclude(root, index_path)
    except OSError as exc:
        print(f"warning: cannot clean the Git exclude: {exc}", file=sys.stderr)

    print(f"Deleted: {index_path}")
    return 0


def cmd_visibility(args: argparse.Namespace) -> int:
    _root, index_path = _locate(args)
    if args.state == "visible":
        h_index.clear_hidden(index_path)
        if h_index.is_hidden(index_path):
            raise h_index.HIndexError(
                f"cannot clear the hidden attribute on {index_path}"
            )
        print("Visibility: visible")
    else:
        h_index.apply_hidden(index_path)
        if h_index.is_hidden(index_path):
            print("Visibility: invisible")
        elif os.name == "nt" or sys.platform == "darwin":
            raise h_index.HIndexError(
                f"cannot set the hidden attribute on {index_path}"
            )
        else:
            print(
                "Visibility: unsupported on this platform "
                "(no per-file hidden attribute; Git exclusion is unchanged)"
            )
    print(f"Index: {index_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    root_parent = argparse.ArgumentParser(add_help=False)
    root_parent.add_argument(
        "--root",
        default=argparse.SUPPRESS,
        help=argparse.SUPPRESS,
    )

    parser = argparse.ArgumentParser(
        prog="ohb",
        description=(
            "Open, move, delete, or toggle visibility of an existing "
            "Hermes-Index file."
        ),
    )
    parser.add_argument(
        "--root",
        default=None,
        help="project root (default: nearest directory containing h_index.md)",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {VERSION}"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    open_parser = subparsers.add_parser(
        "open",
        parents=[root_parent],
        help="print the index or its absolute path",
    )
    open_parser.add_argument(
        "--path",
        action="store_true",
        help="print only the absolute index path",
    )
    open_parser.set_defaults(func=cmd_open)

    move_parser = subparsers.add_parser(
        "move",
        parents=[root_parent],
        help="move the index into another directory",
    )
    move_parser.add_argument(
        "destination",
        help="destination directory outside the current project",
    )
    move_parser.set_defaults(func=cmd_move)

    delete_parser = subparsers.add_parser(
        "delete",
        parents=[root_parent],
        help="delete the index after confirmation",
    )
    delete_parser.add_argument(
        "--yes",
        action="store_true",
        help="skip the confirmation prompt",
    )
    delete_parser.set_defaults(func=cmd_delete)

    visibility_parser = subparsers.add_parser(
        "visibility",
        parents=[root_parent],
        help="show or hide the index with the OS hidden attribute",
    )
    visibility_parser.add_argument(
        "state",
        choices=("visible", "invisible"),
        help="visible clears the hidden attribute; invisible restores it",
    )
    visibility_parser.set_defaults(func=cmd_visibility)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except h_index.HIndexError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

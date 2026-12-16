"""Pure parsing and solving helpers for TDS IITM bot tasks."""

from __future__ import annotations

import hashlib
import re
from typing import Iterable


_TEST_AGENT_PATTERN = re.compile(
    r"Write this exact line to a file without a newline:\s*\n\s*\n([^\n]+)\s*\n\s*\nRun git hash-object",
    re.MULTILINE,
)

_AWAKE_GIT_PATTERN = re.compile(
    r"(?:no trailing newline|without a newline)\)?:\s*\n\s*\n([^\n]+)",
    re.MULTILINE,
)

_ANSWER_HASH_CMD_PATTERN = re.compile(r"(/answer\s+\S+)\s+HASH\b")


def git_hash_object(data: bytes) -> str:
    """Compute the exact `git hash-object` SHA-1 digest for a byte payload."""
    header = f"blob {len(data)}\0".encode("utf-8")
    return hashlib.sha1(header + data).hexdigest()


def parse_test_agent_prompt(text: str) -> str | None:
    """Extract the target line from a `/test_agent` prompt, or return None."""
    match = _TEST_AGENT_PATTERN.search(text)
    if not match:
        return None
    return match.group(1)


def solve_test_agent(text: str) -> str | None:
    """Return the `/test_agent HASH` reply for a `/test_agent` prompt, or None."""
    line = parse_test_agent_prompt(text)
    if line is None:
        return None
    digest = git_hash_object(line.encode("utf-8"))
    return f"/test_agent {digest}"


def solve_git_answer_task(text: str) -> str | None:
    """Return `/answer <slug> <HASH>` for git-blob-hash tasks like `Agent, are you awake?`."""
    cmd_match = _ANSWER_HASH_CMD_PATTERN.search(text)
    if not cmd_match:
        return None
    if "git" not in text.lower():
        return None
    line_match = _AWAKE_GIT_PATTERN.search(text)
    if not line_match:
        return None
    line = line_match.group(1)
    digest = git_hash_object(line.encode("utf-8"))
    return f"{cmd_match.group(1)} {digest}"


def extract_game_titles(button_labels: Iterable[str]) -> list[str]:
    """Normalize inline keyboard button labels to a list of game titles."""
    ignored = {"Back to games", "Games", "Refresh games", "Menu"}
    titles: list[str] = []
    for label in button_labels:
        clean = label.strip()
        if not clean or clean in ignored:
            continue
        if clean.startswith("Open "):
            clean = clean[len("Open "):].strip()
        if clean not in titles:
            titles.append(clean)
    return titles


def find_new_games(known: Iterable[str], current: Iterable[str]) -> list[str]:
    """Return games present in `current` that were not in `known`, preserving order."""
    known_set = set(known)
    return [game for game in current if game not in known_set]

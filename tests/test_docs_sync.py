"""Guardrails to keep documentation in sync with code contracts.

These tests assert structural facts that frequently drift when features or
settings change (environment variables, CHAT_LIMITS keys, calendar entry kinds,
navigation tabs, and local markdown links) without being brittle to prose edits.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from strides_ai import budget, config, kinds

REPO_ROOT = Path(__file__).resolve().parent.parent
README = REPO_ROOT / "README.md"
CLAUDE_MD = REPO_ROOT / "CLAUDE.md"
ENV_EXAMPLE = REPO_ROOT / ".env.example"
TUTORIAL_MD = REPO_ROOT / "docs" / "tutorial.md"
NAV_TS = REPO_ROOT / "web" / "src" / "nav.ts"

# Env vars that are developer/deployment internals documented in CLAUDE.md rather than README.md.
README_OPTIONAL_ENV_VARS = frozenset({"STRIDES_WEB_DIST"})

# Map nav.ts tab ids to the user-facing tab label used in docs/tutorial.md.
TAB_LABELS = {
    "today": "Today",
    "chat": "Coach",
    "activities": "Activities",
    "analytics": "Analytics",
    "calendar": "Calendar",
    "profile": "Profile",
    "memories": "Memories",
    "settings": "Settings",
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _all_env_vars() -> set[str]:
    vars_ = {name.upper() for name in config.Settings.model_fields}
    vars_.update({"STRIDES_DATA_DIR", "STRIDES_WEB_DIST"})
    return vars_


def test_env_vars_documented_in_claude_and_readme():
    claude_text = _read(CLAUDE_MD)
    readme_text = _read(README)

    missing_claude = sorted(v for v in _all_env_vars() if v not in claude_text)
    assert not missing_claude, f"Env vars missing from CLAUDE.md: {missing_claude}"

    missing_readme = sorted(
        v for v in (_all_env_vars() - README_OPTIONAL_ENV_VARS) if v not in readme_text
    )
    assert not missing_readme, f"Env vars missing from README.md: {missing_readme}"


def test_chat_limits_keys_documented():
    limit_keys = {f.name for f in dataclasses.fields(budget.Limits)}
    readme_text = _read(README)
    env_text = _read(ENV_EXAMPLE)

    missing_readme = sorted(k for k in limit_keys if k not in readme_text)
    assert not missing_readme, f"CHAT_LIMITS keys missing from README.md: {missing_readme}"

    missing_env = sorted(k for k in limit_keys if k not in env_text)
    assert not missing_env, f"CHAT_LIMITS keys missing from .env.example: {missing_env}"


def test_calendar_kinds_documented():
    claude_text = _read(CLAUDE_MD)
    tutorial_text = _read(TUTORIAL_MD).lower()

    missing_claude = sorted(k for k in kinds.KINDS if f"`{k}`" not in claude_text)
    assert not missing_claude, f"Calendar kinds missing from CLAUDE.md: {missing_claude}"

    missing_tutorial = sorted(k for k in kinds.KINDS if k not in tutorial_text)
    assert not missing_tutorial, f"Calendar kinds missing from docs/tutorial.md: {missing_tutorial}"


def test_frontend_tabs_documented_in_tutorial():
    nav_text = _read(NAV_TS)
    match = re.search(r"export const TABS = \[(.*?)\] as const;", nav_text, re.DOTALL)
    assert match, "Could not locate TABS constant in web/src/nav.ts"
    tabs_body = re.sub(r"//.*", "", match.group(1))
    tabs = re.findall(r'"([a-z][a-z0-9_-]*)"', tabs_body)
    assert tabs, "No tabs parsed from web/src/nav.ts"

    tutorial_text = _read(TUTORIAL_MD)
    missing = [
        f"{t} ({TAB_LABELS.get(t, t)})"
        for t in tabs
        if f"**{TAB_LABELS.get(t, t.title())}**" not in tutorial_text
    ]
    assert not missing, f"Frontend tabs missing from docs/tutorial.md: {missing}"


def test_local_doc_links_exist():
    doc_files = [
        README,
        CLAUDE_MD,
        REPO_ROOT / "AGENTS.md",
        *sorted((REPO_ROOT / "docs").glob("*.md")),
    ]
    link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    broken: list[str] = []

    for doc in doc_files:
        text = _read(doc)
        for target in link_re.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            rel_path = target.split("#", 1)[0]
            if not rel_path:
                continue
            resolved = (doc.parent / rel_path).resolve()
            if not resolved.exists():
                broken.append(f"{doc.relative_to(REPO_ROOT)} -> {target}")

    assert not broken, f"Broken local doc links: {broken}"


def test_no_stale_date_keyed_calendar_routes_in_docs():
    doc_files = [README, CLAUDE_MD, *sorted((REPO_ROOT / "docs").glob("*.md"))]
    stale = [
        str(doc.relative_to(REPO_ROOT)) for doc in doc_files if "/calendar/plan/" in _read(doc)
    ]
    assert not stale, f"Stale /calendar/plan/ route referenced in: {stale}"

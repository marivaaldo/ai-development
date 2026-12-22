#!/usr/bin/env python3
"""Packs the global AI and development setup into a zip and restores it on another machine."""
import json
import os
import platform
import re
import stat
import subprocess
import sys
import zipfile
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

VERSION = 1
CATEGORIES = ("claude", "codex", "ai", "dev")
# ~/.agents is read by more than one assistant.
SHARED = "shared"
SHARED_WITH = ("claude", "codex")

Env = namedtuple("Env", "home system appdata")
Item = namedtuple("Item", "category arcname path")


class Report:
    def __init__(self):
        self.files, self.redactions, self.left_out, self.errors, self.notes = [], [], [], [], []


def current_env():
    system = {"Windows": "windows", "Darwin": "darwin"}.get(platform.system(), "linux")
    home = Path.home()
    appdata = None
    if system == "windows":
        appdata = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    return Env(home, system, appdata)


def root_dir(env, root):
    if root == "home":
        return env.home
    if env.system == "windows":
        base = env.appdata
    elif env.system == "darwin":
        base = env.home / "Library" / "Application Support"
    else:
        base = env.home / ".config"
    return base / {"vscode": "Code/User", "claude-desktop": "Claude"}[root]


# The allowlist: (pattern over the whole archive path, category, is history).
ALLOW = [(re.compile(pattern), category, history) for pattern, category, history in (
    (r"home/\.claude/(CLAUDE\.md|settings\.json)", "claude", False),
    (r"home/\.claude/(commands|agents|plans)/.+", "claude", False),
    (r"home/\.claude/skills/(?!synced/|\.trash/).+", "claude", False),
    (r"home/\.claude/projects/[^/]+/memory/.+", "claude", False),
    (r"home/\.claude/projects/[^/]+/(?!memory/).+", "claude", True),
    (r"home/\.claude/history\.jsonl", "claude", True),
    (r"home/\.claude\.json", "claude", False),
    (r"home/\.codex/(AGENTS\.md|config\.toml|memories_\d+\.sqlite)", "codex", False),
    (r"home/\.codex/skills/(?!\.system/).+", "codex", False),
    (r"home/\.codex/claude-memory/.+", "codex", False),
    (r"home/\.codex/sessions/.+", "codex", True),
    (r"home/\.codex/session_index\.jsonl", "codex", True),
    (r"home/\.agents/(\.skill-lock\.json|skills/.+)", SHARED, False),
    (r"home/\.gemini/(settings\.json|GEMINI\.md|config/.+)", "ai", False),
    (r"home/\.copilot/(config\.json|mcp-config\.json)", "ai", False),
    (r"home/\.continue/(config\.\w+|\.continuerc\.json|\.continueignore)", "ai", False),
    (r"claude-desktop/claude_desktop_config\.json", "ai", False),
    (r"home/(\.gitconfig|\.npmrc|\.ssh/config|\.ssh/known_hosts|\.aws/config)", "dev", False),
    (r"vscode/(settings\.json|keybindings\.json|snippets/.+)", "dev", False),
)]


def classify(arcname):
    parts = arcname.split("/")
    if any(part in ("", ".", "..") or "\\" in part or ":" in part for part in parts):
        return None
    for pattern, category, history in ALLOW:
        if pattern.fullmatch(arcname):
            return category, history
    return None


def selected(category, categories):
    if category == SHARED:
        return any(c in categories for c in SHARED_WITH)
    return category in categories


# Where each category looks: (root, folder, names to walk). Other entries are reported as left out.
SCAN = {
    "claude": [("home", ".claude", r"CLAUDE\.md|settings\.json|commands|agents|skills|plans|projects|history\.jsonl")],
    "codex": [("home", ".codex",
               r"AGENTS\.md|config\.toml|skills|claude-memory|sessions|session_index\.jsonl|memories_\d+\.sqlite")],
    SHARED: [("home", ".agents", r"\.skill-lock\.json|skills")],
    "ai": [("home", ".gemini", r"settings\.json|GEMINI\.md|config"),
           ("home", ".copilot", r"config\.json|mcp-config\.json"),
           ("home", ".continue", r"config\.\w+|\.continuerc\.json|\.continueignore")],
    "dev": [("home", ".ssh", r"config|known_hosts"), ("home", ".aws", r"config")],
}
SINGLE_FILES = {
    "ai": [("claude-desktop", "claude_desktop_config.json")],
    "dev": [("home", ".gitconfig"), ("home", ".npmrc"), ("vscode", "settings.json"),
            ("vscode", "keybindings.json")],
}
SINGLE_FOLDERS = {"dev": [("vscode", "snippets")]}
PRUNED = ("home/.claude/skills/synced", "home/.claude/skills/.trash", "home/.codex/skills/.system")


def is_dir_link(path):
    """True for a symlink or a Windows junction that points to a folder."""
    info = os.lstat(path)
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return os.path.isdir(path) and (stat.S_ISLNK(info.st_mode) or bool(reparse))


def walk(folder, arcname, skipped):
    """Yields (arcname, path) for the files under a folder, without following folder links."""
    for entry in sorted(os.scandir(folder), key=lambda e: e.name):
        child = f"{arcname}/{entry.name}"
        if is_dir_link(entry.path):
            continue
        if entry.is_dir():
            if child in PRUNED:
                skipped.append(child + "/")
            else:
                yield from walk(entry.path, child, skipped)
        elif entry.is_file():
            yield child, Path(entry.path)


def collect(env, categories, history):
    items, left_out = [], []

    def add(arcname, path):
        found = classify(arcname)
        if found is None:
            left_out.append(shown(arcname))
        elif selected(found[0], categories) and (history or not found[1]):
            items.append(Item(found[0], arcname, path))

    def shown(arcname):
        return arcname[len("home/"):] if arcname.startswith("home/") else arcname

    for key in (*CATEGORIES, SHARED):
        if not selected(key, categories):
            continue
        for root, folder, names in SCAN.get(key, []):
            base = root_dir(env, root) / folder
            if not base.is_dir():
                continue
            for entry in sorted(os.scandir(base), key=lambda e: e.name):
                arcname = f"{root}/{folder}/{entry.name}"
                if not re.fullmatch(names, entry.name):
                    left_out.append(shown(arcname) + ("/" if entry.is_dir() else ""))
                elif entry.is_dir():
                    if not is_dir_link(entry.path):
                        skipped = []
                        for child, path in walk(entry.path, arcname, skipped):
                            add(child, path)
                        left_out.extend(shown(s) for s in skipped)
                else:
                    add(arcname, Path(entry.path))
        for root, name in SINGLE_FILES.get(key, []):
            path = root_dir(env, root) / name
            if path.is_file():
                add(f"{root}/{name}", path)
        for root, name in SINGLE_FOLDERS.get(key, []):
            path = root_dir(env, root) / name
            if path.is_dir():
                for child, file in walk(path, f"{root}/{name}", []):
                    add(child, file)
    return items, left_out


def pack(env, categories, history, output, run=subprocess.run):
    report = Report()
    items, report.left_out = collect(env, categories, history)
    manifest = {
        "version": VERSION,
        "system": env.system,
        "home": str(env.home),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "categories": list(categories),
        "history": history,
    }
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in items:
            try:
                data = item.path.read_bytes()
            except OSError as error:
                report.errors.append(f"{item.path}: {error}")
                continue
            archive.writestr(item.arcname, data)
            report.files.append(item.arcname)
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    return report

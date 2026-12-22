#!/usr/bin/env python3
"""Packs the global AI and development setup into a zip and restores it on another machine."""
import json
import os
import platform
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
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


# --- secrets ---------------------------------------------------------------------------------

MARKER = "<REDACTED>"
Secret = namedtuple("Secret", "key start end")

SECRET_NAME = re.compile(
    r"token|secret|password|passwd|credential|auth(?!or(?!iz))|api[_-]?key|access[_-]?key|private[_-]?key|^key$|_key$",
    re.IGNORECASE)
# Keys that name how to authenticate, not the secret itself.
NOT_A_VALUE = re.compile(r"(type|method|mode|provider|helper|url|file|path)$", re.IGNORECASE)
REFERENCE = re.compile(r"\$\{[^}]*\}|\$\w+|%\w+%")
# Each pattern marks the secret with its last group, or with the whole match.
FORMATS = [re.compile(p, flags) for p, flags in (
    (re.escape(MARKER), 0),
    (r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w-]{20,}|npm_[A-Za-z0-9]{30,}", 0),
    (r"\bsk-[A-Za-z0-9_-]{20,}|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bAIza[\w-]{30,}", 0),
    (r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", 0),
    (r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}", 0),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL),
    (r"[a-z][a-z0-9+.-]*://[^\s/:@\"']*:([^\s/@\"']+)@", re.IGNORECASE),
    (r"\bBearer\s+([\w.~+/=-]{16,})", 0),
    (r"\b(?:password|pwd)=([^;\s\"'&\\]+)", re.IGNORECASE),
)]
JSON_TOKEN = re.compile(
    r'(?P<skip>\s+|\ufeff|//[^\n]*|/\*.*?\*/)|(?P<string>"(?:\\.|[^"\\])*")|(?P<punct>[{}\[\]:,])'
    r'|(?P<literal>true|false|null|-?\d[\d.eE+-]*)', re.DOTALL)


def is_secret_name(name):
    return bool(SECRET_NAME.search(name)) and not NOT_A_VALUE.search(name)


def structure_of(arcname):
    """The syntax whose key names are inspected, or None for free text."""
    name = arcname.rsplit("/", 1)[-1]
    if name == "keybindings.json" or arcname.startswith("vscode/snippets/"):
        return None
    if name.endswith(".json"):
        return "json"
    if name.endswith((".yaml", ".yml")) or name == "config.ts":
        return "yaml"
    if name.endswith(".toml") or name in (".gitconfig", ".npmrc") or arcname.endswith(".aws/config"):
        return "ini"
    return None


def json_strings(text):
    """Yields (key path, start, end) for every string value; accepts comments and trailing commas."""
    tokens, position = [], 0
    while position < len(text):
        match = JSON_TOKEN.match(text, position)
        if not match:
            raise ValueError(f"invalid JSON at character {position}")
        if match.lastgroup != "skip":
            tokens.append((match.lastgroup, match.start(), match.end()))
        position = match.end()
    found, index = [], 0

    def take():
        nonlocal index
        if index >= len(tokens):
            raise ValueError("unexpected end of JSON")
        kind, start, end = tokens[index]
        index += 1
        return kind, start, end

    def value(path):
        nonlocal index
        kind, start, end = take()
        if kind == "string":
            found.append((path, start + 1, end - 1))
        elif kind == "punct" and text[start] in "{[":
            closing, position_in_list = "}" if text[start] == "{" else "]", 0
            while True:
                kind, start, end = take()
                if kind == "punct" and text[start] == closing:
                    return
                if kind == "punct" and text[start] == ",":
                    continue
                if closing == "}":
                    if kind != "string":
                        raise ValueError(f"expected a key at character {start}")
                    name = json.loads(text[start:end])
                    _, colon, _ = take()
                    if text[colon] != ":":
                        raise ValueError(f"expected ':' at character {colon}")
                    value(path + (name,))
                else:
                    index -= 1
                    value(path + (position_in_list,))
                    position_in_list += 1
        elif kind != "literal":
            raise ValueError(f"unexpected character {start}")

    value(())
    if index != len(tokens):
        raise ValueError("data after the JSON value")
    return found


def in_secret_block(path):
    """True under an MCP server's env or headers."""
    for position, part in enumerate(path):
        if part in ("mcpServers", "mcp_servers"):
            return any(p in ("env", "headers") for p in path[position + 1:])
    return False


def json_secrets(text):
    spans, containers = [], []
    previous = {}
    for path, start, end in json_strings(text):
        value = text[start:end]
        key = ".".join(str(p) for p in path)
        containers.append((key, start, end))
        names = [p for p in path if isinstance(p, str)]
        flag = None
        if path and isinstance(path[-1], int):
            flag = previous.get(path[:-1])
            previous[path[:-1]] = value
        if not value or REFERENCE.fullmatch(value):
            continue
        inline = re.match(r"(--?[\w-]+)=", value)
        if (names and is_secret_name(names[-1])) or in_secret_block(path) or (
                flag and flag.startswith("-") and "=" not in flag and is_secret_name(flag)):
            spans.append((key, start, end))
        elif inline and is_secret_name(inline.group(1)):
            spans.append((key, start + inline.end(), end))
    return spans, containers


def line_secrets(text, syntax):
    separator = ":" if syntax == "yaml" else "="
    assignment = re.compile(r"^(\s*(?:-\s+)?)([^\s#;\[" + separator + r"][^" + separator + r"]*?)\s*"
                            + separator + r"\s*(.*?),?\s*$")
    spans, containers, section, stack, offset = [], [], "", [], 0
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        header = re.match(r"^\s*\[+(.*?)\]+\s*$", content)
        match = assignment.match(content)
        if syntax == "ini" and header:
            section = header.group(1)
        elif match:
            indent, name = len(match.group(1)), match.group(2).strip("\"'")
            if syntax == "yaml":
                while stack and stack[-1][0] >= indent:
                    stack.pop()
                parents = [s[1] for s in stack]
                stack.append((indent, name))
            else:
                parents = section.split(".") if section else []
            key = ".".join(parents + [name])
            start, end = offset + match.start(3), offset + match.end(3)
            value = text[start:end]
            if value[:1] == "{" and name in ("env", "headers"):
                for inner in re.finditer(r"([\w.-]+|\"[^\"]*\")\s*[=:]\s*([\"'])(.*?)\2", value):
                    spans.append((f"{key}.{inner.group(1)}", start + inner.start(3), start + inner.end(3)))
            else:
                if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
                    start, end, value = start + 1, end - 1, value[1:-1]
                containers.append((key, start, end))
                block = any(p in ("env", "headers") for p in parents) and any("mcp" in p.lower() for p in parents)
                if value and not REFERENCE.fullmatch(value) and value not in ("true", "false") \
                        and (is_secret_name(name) or block):
                    spans.append((key, start, end))
        offset += len(line)
    return spans, containers


def find_secrets(text, arcname):
    syntax = structure_of(arcname)
    spans, containers = [], []
    if syntax == "json":
        spans, containers = json_secrets(text)
    elif syntax:
        spans, containers = line_secrets(text, syntax)
    for pattern in FORMATS:
        for match in pattern.finditer(text):
            group = pattern.groups
            start, end = match.span(group)
            key = next((k for k, s, e in containers if s <= start and end <= e),
                       f"line {text.count(chr(10), 0, start) + 1}")
            spans.append((key, start, end))
    secrets, seen, last_end = [], {}, -1
    for key, start, end in sorted(spans, key=lambda s: (s[1], -s[2])):
        if start < last_end:
            continue
        seen[key] = seen.get(key, 0) + 1
        secrets.append(Secret(key if seen[key] == 1 else f"{key}#{seen[key]}", start, end))
        last_end = end
    return secrets


def replace_spans(text, replacements):
    for start, end, new in sorted(replacements, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def redact(text, secrets):
    return replace_spans(text, [(s.start, s.end, MARKER) for s in secrets])


def restore_secrets(new, existing, arcname):
    """Puts back, where the package has the marker, the value the destination already holds."""
    try:
        real = {s.key: existing[s.start:s.end] for s in find_secrets(existing, arcname)}
    except ValueError:
        return new
    changes = [(s.start, s.end, real[s.key]) for s in find_secrets(new, arcname)
               if new[s.start:s.end] == MARKER and s.key in real and MARKER not in real[s.key]]
    return replace_spans(new, changes)


def redact_bytes(data, arcname):
    """Returns (clean data, keys redacted). Raises ValueError for a configuration that cannot be scanned."""
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    structured = structure_of(arcname) is not None
    try:
        if structured and encoding != "utf-8":
            raise ValueError("not UTF-8")
        text = data.decode(encoding)
    except UnicodeDecodeError:
        if structured:
            raise ValueError("not UTF-8")
        encoding = "latin-1"
        text = data.decode(encoding)
    secrets = [s for s in find_secrets(text, arcname) if text[s.start:s.end] != MARKER]
    if not secrets:
        return data, []
    return redact(text, secrets).encode(encoding), [s.key for s in secrets]


def redact_sqlite(path):
    """Redacts every text value of a database copy and drops the deleted data it still holds."""
    keys = []
    connection = sqlite3.connect(path)
    try:
        tables = connection.execute("select name from sqlite_master where type = 'table'").fetchall()
        for (table,) in tables:
            columns = [c[1] for c in connection.execute(f'pragma table_info("{table}")')]
            for column in columns:
                query = f'select distinct "{column}" from "{table}" where typeof("{column}") = \'text\''
                for (value,) in connection.execute(query).fetchall():
                    secrets = find_secrets(value, "database")
                    secrets = [s for s in secrets if value[s.start:s.end] != MARKER]
                    if secrets:
                        connection.execute(f'update "{table}" set "{column}" = ? where "{column}" = ?',
                                           (redact(value, secrets), value))
                        keys.append(f"{table}.{column}")
        connection.commit()
        connection.execute("vacuum")
    finally:
        connection.close()
    return keys


def read_item(item):
    """Returns (clean data, keys redacted) for a file about to be packed."""
    if not item.arcname.endswith(".sqlite"):
        return redact_bytes(item.path.read_bytes(), item.arcname)
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy.sqlite"
        source, target = sqlite3.connect(item.path), sqlite3.connect(copy)
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
        keys = redact_sqlite(copy)
        return copy.read_bytes(), keys


# --- pack ------------------------------------------------------------------------------------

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
                data, keys = read_item(item)
            except (OSError, ValueError, sqlite3.Error) as error:
                report.errors.append(f"{item.path}: {error}")
                continue
            archive.writestr(item.arcname, data)
            report.files.append(item.arcname)
            report.redactions.extend((item.arcname, key) for key in keys)
        manifest["redactions"] = [{"file": f, "key": k} for f, k in report.redactions]
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    return report

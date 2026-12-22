#!/usr/bin/env python3
"""Packs the global AI and development setup into a zip and restores it on another machine."""
import argparse
import json
import os
import platform
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter, namedtuple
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
    "claude": [("home", ".claude.json")],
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


def is_broken_link(path):
    info = os.lstat(path)
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return (stat.S_ISLNK(info.st_mode) or bool(reparse)) and not os.path.exists(path)


def walk(folder, arcname, skipped):
    """Yields (arcname, path) for the files under a folder, without following folder links."""
    for entry in sorted(os.scandir(folder), key=lambda e: e.name):
        child = f"{arcname}/{entry.name}"
        if is_dir_link(entry.path):
            continue
        if is_broken_link(entry.path):
            skipped.append(child)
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
    if not tokens:
        return found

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
    if item.arcname == "home/.claude.json":
        data = claude_json_subset(json.loads(item.path.read_text(encoding="utf-8-sig")))
        return redact_bytes(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"), item.arcname)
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


# --- what is listed instead of copied ---------------------------------------------------------

CLAUDE_JSON_PROJECT_KEYS = ("allowedTools", "mcpServers", "enabledMcpjsonServers", "disabledMcpjsonServers")


def claude_json_subset(data):
    """The parts of ~/.claude.json that are setup; the rest is the account and the machine's state."""
    projects = {}
    for path, project in data.get("projects", {}).items():
        kept = {k: project[k] for k in CLAUDE_JSON_PROJECT_KEYS if project.get(k)}
        if kept:
            projects[path] = kept
    subset = {}
    if data.get("mcpServers"):
        subset["mcpServers"] = data["mcpServers"]
    if projects:
        subset["projects"] = projects
    return subset


def read_json(path, report):
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        report.errors.append(f"{path}: {error}")
        return {}


def child_names(folder):
    return sorted(e.name for e in os.scandir(folder) if e.is_dir()) if folder.is_dir() else []


def claude_plugins(env, report):
    folder = env.home / ".claude" / "plugins"
    marketplaces = {}
    for name, entry in read_json(folder / "known_marketplaces.json", report).items():
        source = entry.get("source", {})
        location = source.get("repo") or source.get("url") or source.get("path")
        if location:
            marketplaces[name] = location
    installed = read_json(folder / "installed_plugins.json", report).get("plugins", {})
    return {"marketplaces": marketplaces, "plugins": sorted(installed)}


def codex_plugins(env):
    cache = env.home / ".codex" / "plugins" / "cache"
    return [f"{plugin}@{market}" for market in child_names(cache) for plugin in child_names(cache / market)]


def locked_skills(env, report):
    skills = read_json(env.home / ".agents" / ".skill-lock.json", report).get("skills", {})
    return [{"name": name, "sourceUrl": entry.get("sourceUrl", "")} for name, entry in sorted(skills.items())]


def skill_links(env, report):
    """Links from ~/.claude/skills into ~/.agents/skills, to be recreated on the destination."""
    links, folder = {}, env.home / ".claude" / "skills"
    shared = os.path.realpath(env.home / ".agents" / "skills")
    if not folder.is_dir():
        return links
    for entry in sorted(os.scandir(folder), key=lambda e: e.name):
        if not is_dir_link(entry.path):
            continue
        target = os.path.realpath(entry.path)
        if os.path.normcase(os.path.dirname(target)) == os.path.normcase(shared):
            links[f"home/.claude/skills/{entry.name}"] = f"home/.agents/skills/{os.path.basename(target)}"
        else:
            report.notes.append(f"skill link not packed, it points outside ~/.agents/skills: {entry.path} -> {target}")
    return links


def vscode_extensions(run, report):
    try:
        result = run([shutil.which("code") or "code", "--list-extensions"],
                     capture_output=True, text=True, timeout=60)
        if result.returncode == 0:
            return [line.strip() for line in result.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        pass
    report.notes.append("VS Code extensions not listed: the 'code' command did not run")
    return []


# --- paths -----------------------------------------------------------------------------------

SEPARATOR = r"(?:\\\\|\\|/)"
# A component of the path that follows a mapped prefix; stops before a following option or argument.
COMPONENT = r"""(?:(?!\s-|\s/)[^\\/"'\n<>|:*?])+"""


def encode_project(path):
    """The folder name Claude Code gives a project under ~/.claude/projects."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def split_path(path):
    return re.split(r"[\\/]+", path.rstrip("\\/"))


def is_windows_path(path):
    return bool(re.match(r"[A-Za-z]:", path))


def rewrite_paths(text, mappings, system):
    """Replaces old path prefixes, longest first and in one pass, in any separator or escaping form."""
    ordered = sorted((m for m in mappings if m[0] and m[0] != m[1]), key=lambda m: -len(m[0]))
    if not ordered:
        return text
    prefixes = []
    for index, (old, _) in enumerate(ordered):
        prefix = SEPARATOR.join(re.escape(part) for part in split_path(old))
        if is_windows_path(old):
            prefix = f"(?i:{prefix})"
        prefixes.append(f"(?P<m{index}>{prefix})")
    pattern = re.compile(r"(?<![\w.-])(?:" + "|".join(prefixes) + r")(?![\w-]|\.\w)"
                         + f"(?P<rest>(?:{SEPARATOR}{COMPONENT})*)")

    def replace(match):
        index = next(i for i in range(len(ordered)) if match.group(f"m{i}") is not None)
        old, new = ordered[index]
        found = match.group(0)
        separator = "/"
        if system == "windows" and is_windows_path(old):
            separator = "\\\\" if "\\\\" in found else "\\" if "\\" in found else "/"
        parts = split_path(new) + [p for p in re.split(SEPARATOR, match.group("rest")) if p]
        return separator.join(parts)

    return pattern.sub(replace, text)


def transcript_cwd(folder):
    """The working folder recorded in the project's transcripts that matches the folder name."""
    for transcript in sorted(folder.glob("*.jsonl")):
        try:
            with transcript.open(encoding="utf-8", errors="replace") as lines:
                for line in lines:
                    found = re.search(r'"cwd":\s*("(?:\\.|[^"\\])*")', line)
                    if found:
                        cwd = json.loads(found.group(1))
                        if encode_project(cwd).lower() == folder.name.lower():
                            return cwd
        except (OSError, ValueError):
            continue
    return None


def project_paths(env):
    """Real path of each Claude project folder; folders whose path cannot be found are absent."""
    folder = env.home / ".claude" / "projects"
    try:
        known = json.loads((env.home / ".claude.json").read_text(encoding="utf-8-sig")).get("projects", {})
    except (OSError, ValueError):
        known = {}
    by_name = {encode_project(path).lower(): path for path in known}
    paths = {}
    for name in child_names(folder):
        path = by_name.get(name.lower()) or transcript_cwd(folder / name)
        if path:
            paths[name] = path
    return paths


def common_parent(paths):
    parents = Counter("/".join(split_path(path)[:-1]) for path in paths)
    return parents.most_common(1)[0][0] if parents else ""


# --- pack ------------------------------------------------------------------------------------

def pack(env, categories, history, output, run=None):
    report = Report()
    items, left_out = collect(env, categories, history)
    manifest = {
        "version": VERSION,
        "system": env.system,
        "home": str(env.home),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "categories": list(categories),
        "history": history,
        "plugins": {}, "skills": [], "links": {}, "vscodeExtensions": [], "projects": {}, "reposDir": "",
    }
    if "claude" in categories:
        manifest["plugins"]["claude"] = claude_plugins(env, report)
        manifest["links"] = skill_links(env, report)
        manifest["projects"] = project_paths(env)
        manifest["reposDir"] = common_parent(manifest["projects"].values())
        packed = {item.arcname.split("/")[3] for item in items
                  if item.arcname.startswith("home/.claude/projects/")}
        report.notes.extend(f"project path unknown, the folder keeps its name: {name}"
                            for name in sorted(packed - set(manifest["projects"])))
    if "codex" in categories:
        manifest["plugins"]["codex"] = codex_plugins(env)
    if "ai" in categories:
        manifest["plugins"]["copilot"] = child_names(env.home / ".copilot" / "installed-plugins")
    if selected(SHARED, categories):
        manifest["skills"] = locked_skills(env, report)
    if "dev" in categories:
        manifest["vscodeExtensions"] = vscode_extensions(run or subprocess.run, report)

    # Third-party skills are reinstalled from their source instead of copied.
    listed = tuple(f"home/.agents/skills/{skill['name']}/" for skill in manifest["skills"])
    report.left_out = []
    for name in left_out:
        path = env.home / name
        if os.path.lexists(path) and is_broken_link(path):
            report.notes.append(f"broken link, not packed: {path}")
        else:
            report.left_out.append(name)

    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in items:
            if item.arcname.startswith(listed):
                continue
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


# --- restore ---------------------------------------------------------------------------------

Action = namedtuple("Action", "arcname dest data exists changed missing")

# Files whose paths are rewritten. Instructions and memories are the user's text and stay as they are.
CONFIGS = re.compile(r"home/(\.claude\.json|\.claude/settings\.json|\.codex/config\.toml|\.gemini/settings\.json|"
                     r"\.copilot/(config|mcp-config)\.json|\.continue/.+)|claude-desktop/.+|vscode/settings\.json")
TRANSCRIPTS = re.compile(r"home/\.(claude/projects|codex/sessions)/.+\.jsonl")


def read_manifest(zip_path):
    with zipfile.ZipFile(zip_path) as archive:
        try:
            manifest = json.loads(archive.read("manifest.json"))
        except KeyError:
            raise ValueError("not a package: manifest.json is missing")
    if manifest.get("version") != VERSION:
        raise ValueError(f"unsupported package version: {manifest.get('version')}")
    return manifest


def default_repos_dir(manifest, env):
    """Where the old repositories folder would be under the new home."""
    old = manifest.get("reposDir", "")
    if not old:
        return ""
    return rewrite_paths(old, [(manifest["home"], str(env.home))], env.system)


def build_mappings(manifest, env, repos_dir=None):
    mappings = []
    if manifest.get("reposDir"):
        mappings.append((manifest["reposDir"], repos_dir or default_repos_dir(manifest, env)))
    mappings.append((manifest["home"], str(env.home)))
    return mappings


def drop_section(text, name):
    return re.sub(rf"(?ms)^\[{re.escape(name)}\]\r?\n.*?(?=^\[|\Z)", "", text)


def rewrite_cwd(text, mappings, system):
    def replace(match):
        cwd = json.loads(match.group(2))
        new = rewrite_paths(cwd, mappings, system)
        return match.group(0) if new == cwd else match.group(1) + json.dumps(new, ensure_ascii=False)

    return re.sub(r'("cwd":\s*)("(?:\\.|[^"\\])*")', replace, text)


def merge_claude_json(package, existing):
    merged = json.loads(json.dumps(existing))
    for name, server in package.get("mcpServers", {}).items():
        merged.setdefault("mcpServers", {})[name] = server
    for path, project in package.get("projects", {}).items():
        merged.setdefault("projects", {}).setdefault(path, {}).update(project)
    return merged


def adapt(arcname, data, existing, env, manifest, mappings):
    """The content to write on this machine, from the packaged content and what is already there."""
    if arcname.endswith(".sqlite"):
        return data
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    if TRANSCRIPTS.fullmatch(arcname):
        text = rewrite_cwd(text, mappings, env.system)
    elif CONFIGS.fullmatch(arcname):
        text = rewrite_paths(text, mappings, env.system)
    if arcname == "home/.codex/config.toml" and env.system != "windows":
        text = drop_section(text, "windows")
    old = existing.decode("utf-8", errors="replace") if existing is not None else None
    if old is not None and MARKER in text:
        text = restore_secrets(text, old, arcname)
    if arcname == "home/.claude.json":
        current = json.loads(old.lstrip("\ufeff")) if old else {}
        merged = merge_claude_json(json.loads(text), current)
        if old and merged == current:
            return existing
        text = json.dumps(merged, indent=2, ensure_ascii=False)
    return text.encode("utf-8")


def missing_secrets(arcname, data, manifest):
    """Keys the user still has to fill in."""
    if arcname.endswith(".sqlite"):
        return [r["key"] for r in manifest.get("redactions", []) if r["file"] == arcname]
    if MARKER.encode() not in data:
        return []
    text = data.decode("utf-8", errors="replace").lstrip("\ufeff")
    try:
        return [s.key for s in find_secrets(text, arcname) if MARKER in text[s.start:s.end]]
    except ValueError:
        return ["(see file)"]


def destination(env, arcname, manifest, mappings):
    root, rel = arcname.split("/", 1)
    project = re.match(r"\.claude/projects/([^/]+)/(.+)", rel)
    real = manifest.get("projects", {}).get(project.group(1)) if project else None
    if real:
        folder = encode_project(rewrite_paths(real, mappings, env.system))
        rel = f".claude/projects/{folder}/{project.group(2)}"
    return root_dir(env, root).joinpath(*rel.split("/"))


def unmapped_paths(arcname, data, env):
    text = data.decode("utf-8", errors="replace").replace("\\\\", "\\").replace("\\", "/")
    home = str(env.home).replace("\\", "/").lower()
    found = re.findall(r"(?<![\w.])(?:[A-Za-z]:/|/(?:Users|home)/)[^\"'\n]*", text)
    return sorted({f"{arcname}: path not mapped: {p}" for p in found if not p.lower().startswith(home) and not os.path.exists(p)})


def plan_restore(env, zip_path, categories, mappings):
    manifest = read_manifest(zip_path)
    actions, notes = [], []
    with zipfile.ZipFile(zip_path) as archive:
        for arcname in archive.namelist():
            if arcname == "manifest.json":
                continue
            found = classify(arcname)
            if found is None:
                notes.append(f"refused, not an allowed destination: {arcname}")
                continue
            if not selected(found[0], categories):
                continue
            dest = destination(env, arcname, manifest, mappings)
            try:
                existing = dest.read_bytes() if dest.exists() else None
                data = adapt(arcname, archive.read(arcname), existing, env, manifest, mappings)
            except (OSError, ValueError) as error:
                notes.append(f"failed: {dest}: {error}")
                continue
            if CONFIGS.fullmatch(arcname):
                notes.extend(unmapped_paths(arcname, data, env))
            actions.append(Action(arcname, dest, data, existing is not None, data != existing,
                                  missing_secrets(arcname, data, manifest)))
    return actions, notes


def apply_restore(env, actions, backup_dir):
    report = Report()
    for action in actions:
        report.redactions.extend((action.arcname, key) for key in action.missing)
        if not action.changed:
            continue
        try:
            # A database's journal files belong to the old content.
            siblings = [Path(str(action.dest) + s) for s in ("-wal", "-shm")] \
                if action.arcname.endswith(".sqlite") else []
            for path in [action.dest] + siblings:
                if path.exists():
                    saved = backup_dir.joinpath(*action.arcname.split("/")[:-1], path.name)
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, saved)
                    report.notes.append(f"backed up: {path}")
            for path in siblings:
                path.unlink(missing_ok=True)
            action.dest.parent.mkdir(parents=True, exist_ok=True)
            action.dest.write_bytes(action.data)
        except OSError as error:
            report.errors.append(f"{action.dest}: {error}")
            continue
        report.files.append(action.arcname)
    return report


# --- reinstall -------------------------------------------------------------------------------

# Package values go into commands, and on Windows some of those programs are batch files.
SAFE_VALUE = re.compile(r"(?!-)[A-Za-z0-9._@:/+~-]+")
SKILL_NAME = re.compile(r"(?!\.+$)[^/\\:]+")


def install_commands(manifest, categories):
    plugins = manifest.get("plugins", {})
    if "claude" in categories:
        claude = plugins.get("claude", {})
        for source in claude.get("marketplaces", {}).values():
            yield ["claude", "plugin", "marketplace", "add", source], [source]
        for plugin in claude.get("plugins", []):
            yield ["claude", "plugin", "install", plugin], [plugin]
    if selected(SHARED, categories):
        for skill in manifest.get("skills", []):
            values = [skill.get("sourceUrl", ""), skill.get("name", "")]
            yield ["npx", "--yes", "skills", "add", values[0], "--skill", values[1], "-g", "-y"], values
    if "dev" in categories:
        for extension in manifest.get("vscodeExtensions", []):
            yield ["code", "--install-extension", extension], [extension]


def make_link(link, target):
    if os.name == "nt":
        # A junction needs no administrator rights or developer mode.
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def restore_links(env, links, done, manual):
    for link, target in links.items():
        names = []
        for value, prefix in ((link, "home/.claude/skills/"), (target, "home/.agents/skills/")):
            name = value[len(prefix):] if value.startswith(prefix) else ""
            names.append(name if SKILL_NAME.fullmatch(name) else None)
        if None in names:
            manual.append(f"refused, not a skill link: {link} -> {target}")
            continue
        path = env.home / ".claude" / "skills" / names[0]
        source = env.home / ".agents" / "skills" / names[1]
        if os.path.lexists(path):
            continue
        if not source.is_dir():
            manual.append(f"skill {names[0]}: link it to {source} after installing it")
            continue
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                make_link(path, source)
                done.append(f"linked {path}")
            except OSError:
                shutil.copytree(source, path)
                done.append(f"copied {source} to {path}, the system refused a link")
        except OSError as error:
            manual.append(f"skill {names[0]}: {error}")


def reinstall(env, manifest, categories, install, run=None, which=shutil.which):
    """Returns (what was done, what is left to do by hand)."""
    run = run or subprocess.run
    done, manual = [], []
    for command, values in install_commands(manifest, categories):
        line = " ".join(command)
        if not all(SAFE_VALUE.fullmatch(value) for value in values):
            manual.append(f"refused, unsafe value in the package: {values!r}")
            continue
        program = which(command[0])
        if not install or not program:
            manual.append(line)
            continue
        try:
            result = run([program] + command[1:], capture_output=True, text=True, timeout=600,
                         stdin=subprocess.DEVNULL)
            (done if result.returncode == 0 else manual).append(line)
        except (OSError, subprocess.SubprocessError):
            manual.append(line)
    if "claude" in categories:
        restore_links(env, manifest.get("links", {}), done, manual)
    for tool, key in (("Codex", "codex"), ("Copilot", "copilot")):
        category = "codex" if key == "codex" else "ai"
        if category in categories:
            manual.extend(f"{tool} plugin to reinstall: {name}"
                          for name in manifest.get("plugins", {}).get(key, []))
    return done, manual


# --- command line ----------------------------------------------------------------------------

LABELS = {"claude": "Claude Code", "codex": "Codex", "ai": "Other assistants (Gemini, Copilot, Continue)",
          "dev": "Development environment (git, npm, SSH and AWS config, VS Code)"}
BACKUP_FOLDER = ".env-transfer-backup"


def category_list(value):
    names = [name.strip() for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in CATEGORIES]
    if unknown or not names:
        raise argparse.ArgumentTypeError(f"choose from {','.join(CATEGORIES)}")
    return names


def mapping(value):
    old, separator, new = value.partition("=")
    if not (old and separator and new):
        raise argparse.ArgumentTypeError("expected OLD=NEW")
    return old, new


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="env-transfer.py", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("pack", "restore"):
        command = commands.add_parser(name)
        command.add_argument("--only", type=category_list, help="categories, without asking: " + ",".join(CATEGORIES))
        if name == "pack":
            command.add_argument("--history", action="store_true", help="include conversation history")
            command.add_argument("--output", type=Path, help="package to write")
        else:
            command.add_argument("file", type=Path)
            command.add_argument("--map", action="append", default=[], type=mapping, metavar="OLD=NEW")
            command.add_argument("--dry-run", action="store_true", help="show the plan and stop")
            command.add_argument("--no-install", action="store_true", help="print install commands, run none")
    return parser.parse_args(argv)


def confirm(question, input_fn):
    return input_fn(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def choose(options, input_fn):
    """options: (category, detail). Returns the chosen categories, or an empty list."""
    for number, (category, detail) in enumerate(options, 1):
        print(f"  {number}. {LABELS[category]}{detail}")
    while True:
        answer = input_fn("Numbers separated by spaces, 'all', or empty to cancel: ").strip().lower()
        if not answer:
            return []
        if answer == "all":
            return [category for category, _ in options]
        numbers = answer.replace(",", " ").split()
        if all(n.isdigit() and 1 <= int(n) <= len(options) for n in numbers):
            return [options[int(n) - 1][0] for n in numbers]
        print("Not a choice on the list.")


def size_of(items):
    total = 0
    for item in items:
        try:
            total += item.path.stat().st_size
        except OSError:
            pass
    return f"{total / 1024:.0f} KB" if total < 1024 * 1024 else f"{total / 1024 / 1024:.1f} MB"


def section(title, lines):
    if lines:
        print(f"\n{title} ({len(lines)}):")
        for line in lines:
            print(f"  {line}")


def run_pack(args, env, input_fn):
    categories, history = args.only, args.history
    if not categories:
        options = []
        for category in CATEGORIES:
            items = collect(env, [category], False)[0]
            if items:
                options.append((category, f" - {len(items)} files, {size_of(items)}"))
        print("What should be packed?")
        categories = choose(options, input_fn)
        if not categories:
            print("Nothing chosen.")
            return 0
        history = history or confirm("Include conversation history?", input_fn)
    output = args.output or Path(f"env-{platform.node() or 'host'}-{datetime.now():%Y-%m-%d}.zip")
    report = pack(env, categories, history, output)
    print(f"\n{len(report.files)} files packed into {output.resolve()}")
    section("Secrets removed", [f"{name}: {key}" for name, key in report.redactions])
    section("Found and left out", report.left_out)
    section("Notes", report.notes)
    section("Errors", report.errors)
    print("\nSecrets are found by pattern, so one written in free text can be missed. "
          "Keep the package private.")
    return 1 if report.errors else 0


def run_restore(args, env, input_fn):
    try:
        manifest = read_manifest(args.file)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"Cannot use {args.file}: {error}", file=sys.stderr)
        return 2
    categories, repos_dir = args.only, None
    if not categories:
        print("What should be restored?")
        categories = choose([(c, "") for c in manifest.get("categories", []) if c in CATEGORIES], input_fn)
        if not categories:
            print("Nothing chosen.")
            return 0
        if manifest.get("reposDir"):
            default = default_repos_dir(manifest, env)
            answer = input_fn(f"Repositories folder here (was {manifest['reposDir']}) [{default}]: ")
            repos_dir = os.path.expanduser(answer.strip()) or default
    mappings = list(args.map) + build_mappings(manifest, env, repos_dir)
    actions, notes = plan_restore(env, args.file, categories, mappings)
    changes = [a for a in actions if a.changed]
    section("To overwrite (a backup is kept)", [str(a.dest) for a in changes if a.exists])
    section("To create", [str(a.dest) for a in changes if not a.exists])
    section("Notes", notes)
    print(f"\n{len(actions) - len(changes)} files are already up to date.")
    if args.dry_run:
        return 0
    if not args.only:
        print("Close the AI tools first, they may rewrite their files while running.")
        if not confirm("Apply?", input_fn):
            print("Nothing written.")
            return 0

    report = apply_restore(env, actions, env.home / BACKUP_FOLDER / f"{datetime.now():%Y%m%d-%H%M%S-%f}")
    done, manual = reinstall(env, manifest, categories, not args.no_install)
    print(f"\n{len(report.files)} files restored.")
    section("Backed up", [n[len("backed up: "):] for n in report.notes])
    if report.notes:
        print(f"  Copies are in {env.home / BACKUP_FOLDER}")
    section("Fill in (removed from the package)", [f"{name}: {key}" for name, key in report.redactions])
    section("Reinstalled", done)
    section("Not reinstalled, run by hand", manual)
    logins = {"claude": "Claude Code: run `claude` and /login", "codex": "Codex: run `codex login`",
              "ai": "Gemini, Copilot and Continue: sign in again", "dev": "git, npm and AWS credentials, and SSH keys"}
    section("Log in again", [logins[c] for c in categories if c in logins])
    section("Errors", report.errors)
    failed = report.errors or any(note.startswith("failed:") for note in notes)
    return 1 if failed else 0


def main(argv, env=None, input_fn=input):
    try:
        args = parse_args(argv)
    except SystemExit as exit_request:
        return exit_request.code
    handler = run_pack if args.command == "pack" else run_restore
    try:
        return handler(args, env or current_env(), input_fn)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    # A redirected Windows console may not encode every path.
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main(sys.argv[1:]))

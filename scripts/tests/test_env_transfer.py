import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "env-transfer.py"
spec = importlib.util.spec_from_file_location("env_transfer", SCRIPT)
m = importlib.util.module_from_spec(spec)
sys.modules["env_transfer"] = m
spec.loader.exec_module(m)


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)

    def make_home(self, files, system="linux", name="home"):
        home = self.tmp / name
        for rel, content in files.items():
            path = home / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        home.mkdir(parents=True, exist_ok=True)
        appdata = home / "AppData" / "Roaming" if system == "windows" else None
        return m.Env(home, system, appdata)

    def entries(self, path):
        with zipfile.ZipFile(path) as z:
            return {n: z.read(n) for n in z.namelist()}

    def manifest(self, path):
        return json.loads(self.entries(path)["manifest.json"])


class Allowlist(Base):
    def test_classify(self):
        self.assertEqual(m.classify("home/.claude/CLAUDE.md"), ("claude", False))
        self.assertEqual(m.classify("home/.claude/projects/p/memory/a.md"), ("claude", False))
        self.assertEqual(m.classify("home/.claude/projects/p/s.jsonl"), ("claude", True))
        self.assertEqual(m.classify("home/.codex/sessions/2026/x.jsonl"), ("codex", True))
        self.assertEqual(m.classify("home/.ssh/config"), ("dev", False))
        for name in ("home/.claude/.credentials.json", "home/.codex/auth.json", "home/.ssh/id_ed25519",
                     "home/.aws/credentials", "home/.gemini/oauth_creds.json",
                     "home/.claude/skills/synced/x/SKILL.md", "home/.codex/skills/.system/x/SKILL.md",
                     "home/../x", "home//etc/x", "home/C:/x", "home/.ssh/authorized_keys", "other/x"):
            self.assertIsNone(m.classify(name), name)


class Pack(Base):
    FILES = {
        ".claude/CLAUDE.md": "rules",
        ".claude/projects/p/memory/MEMORY.md": "memory",
        ".claude/projects/p/s.jsonl": "{}",
        ".claude/.credentials.json": "{}",
        ".claude/cache/x": "x",
        ".codex/AGENTS.md": "codex",
    }

    def test_pack_respects_category_and_history(self):
        env = self.make_home(self.FILES)
        out = self.tmp / "a.zip"
        report = m.pack(env, ["claude"], False, out)
        self.assertEqual(set(self.entries(out)), {
            "manifest.json", "home/.claude/CLAUDE.md", "home/.claude/projects/p/memory/MEMORY.md"})
        self.assertIn(".claude/.credentials.json", report.left_out)
        self.assertIn(".claude/cache/", report.left_out)
        self.assertEqual(self.manifest(out)["version"], 1)

        m.pack(env, ["claude"], True, out)
        self.assertIn("home/.claude/projects/p/s.jsonl", self.entries(out))

    def test_locked_file_is_reported_and_rest_packed(self):
        env = self.make_home(self.FILES)
        real = Path.read_bytes

        def read(path):
            if path.name == "CLAUDE.md":
                raise PermissionError("locked")
            return real(path)

        out = self.tmp / "a.zip"
        with mock.patch.object(Path, "read_bytes", read):
            report = m.pack(env, ["claude"], False, out)
        self.assertEqual(len(report.errors), 1)
        self.assertIn("CLAUDE.md", report.errors[0])
        self.assertIn("home/.claude/projects/p/memory/MEMORY.md", self.entries(out))


class Secrets(Base):
    # Built at run time so that this file holds nothing that looks like a real token.
    GH = "ghp_" + "A1b2C3d4E5" * 4
    ANT = "sk-" + "ant-" + "abcdefghij" * 3
    AWS = "AKIA" + "ABCDEFGHIJKLMNOP"

    def test_planted_secrets_never_reach_the_zip(self):
        planted = ["plant-env", "plant-header", "plant-flag", "plant-next", "plant-dbpass", "plant-npm",
                   "plant-git", "plant-toml", "plant-yaml", "PLANTKEYBODY", self.GH, self.ANT, self.AWS]
        servers = {"a": {"env": {"ANY": "plant-env"}, "headers": {"X": "plant-header"},
                         "args": ["--api-key=plant-flag", "--token", "plant-next",
                                  "postgres://user:plant-dbpass@host/db"]}}
        env = self.make_home({
            ".claude/settings.json": json.dumps({"mcpServers": servers}),
            ".claude/projects/p/memory/m.md":
                f"{self.GH} and {self.ANT}\n{self.AWS}\n-----BEGIN RSA PRIVATE KEY-----\n"
                "PLANTKEYBODY\n-----END RSA PRIVATE KEY-----\n",
            ".codex/config.toml": '[mcp_servers.x]\nenv = { A = "plant-toml" }\n',
            ".continue/config.yaml": "models:\n  - name: m\n    apiKey: plant-yaml\n",
            ".npmrc": "//registry.npmjs.org/:_authToken=plant-npm\n",
            ".gitconfig": '[url "https://me:plant-git@github.com/"]\n\tinsteadOf = gh:\n',
        })
        database = env.home / ".codex" / "memories_1.sqlite"
        connection = sqlite3.connect(database)
        connection.execute("create table t (note text)")
        connection.execute("insert into t values (?)", (self.GH,))
        connection.execute("insert into t values (?)", (self.ANT,))
        connection.execute("delete from t where note = ?", (self.ANT,))
        connection.commit()
        connection.close()

        out = self.tmp / "a.zip"
        report = m.pack(env, list(m.CATEGORIES), False, out)
        self.assertEqual(report.errors, [])
        for name, data in self.entries(out).items():
            for secret in planted:
                self.assertNotIn(secret.encode(), data, f"{secret} in {name}")
        files = {r["file"] for r in self.manifest(out)["redactions"]}
        self.assertTrue({"home/.claude/settings.json", "home/.npmrc", "home/.gitconfig",
                         "home/.codex/memories_1.sqlite"} <= files, files)

    def test_harmless_values_survive(self):
        settings = '{\n  // note\n  "author": "me", "maxTokens": 100, "selectedAuthType": "oauth",\n' \
                   '  "apiKey": "${API_KEY}",\n}\n'
        env = self.make_home({
            ".claude/settings.json": settings,
            ".config/Code/User/keybindings.json": '[{"key": "ctrl+s", "command": "x"}]',
        })
        out = self.tmp / "a.zip"
        report = m.pack(env, ["claude", "dev"], False, out)
        entries = self.entries(out)
        self.assertEqual(entries["home/.claude/settings.json"].decode(), settings)
        self.assertIn(b'"ctrl+s"', entries["vscode/keybindings.json"])
        self.assertEqual(report.redactions, [])

    def test_unscannable_config_is_left_out(self):
        env = self.make_home({
            ".claude/settings.json": '{"apiKey": "plant-broken"',
            ".npmrc": "_authToken=plant-wide".encode("utf-16"),
        })
        out = self.tmp / "a.zip"
        report = m.pack(env, ["claude", "dev"], False, out)
        self.assertEqual(set(self.entries(out)), {"manifest.json"})
        self.assertEqual(len(report.errors), 2)

    def test_restore_secrets_keeps_destination_value(self):
        name = "home/.claude/settings.json"
        package = '{"mcpServers": {"a": {"env": {"TOKEN": "<REDACTED>"}, "args": ["p://u:<REDACTED>@h"]}}}'
        existing = '{"mcpServers": {"a": {"env": {"TOKEN": "real"}, "args": ["p://u:pw@h"]}}}'
        self.assertEqual(m.restore_secrets(package, existing, name),
                         '{"mcpServers": {"a": {"env": {"TOKEN": "real"}, "args": ["p://u:pw@h"]}}}')
        self.assertEqual(m.restore_secrets(package, "{}", name), package)


if __name__ == "__main__":
    unittest.main()

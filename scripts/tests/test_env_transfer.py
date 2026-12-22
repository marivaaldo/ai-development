import importlib.util
import json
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


if __name__ == "__main__":
    unittest.main()

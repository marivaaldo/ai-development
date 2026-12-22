import contextlib
import importlib.util
import io
import json
import os
import shutil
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
        # No test runs an external program.
        patcher = mock.patch.object(m.subprocess, "run", side_effect=FileNotFoundError("no program"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_home(self, files, system="linux", name="home"):
        home = self.tmp / name
        for rel, content in files.items():
            path = home / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        home.mkdir(parents=True, exist_ok=True)
        appdata = home / "AppData" / "Roaming" if system == "windows" else None
        return m.Env(home, system, appdata)

    def link(self, link, target):
        """A folder link: a junction on Windows, which needs no privileges, else a symlink."""
        link.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)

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


class Extras(Base):
    def test_claude_json_drops_account_data(self):
        data = {"oauthAccount": {"emailAddress": "a@b.c"}, "userID": "u", "mcpServers": {"s": {"command": "x"}},
                "projects": {"/p": {"allowedTools": ["Bash"], "history": ["h"]}, "/q": {"history": []}}}
        env = self.make_home({".claude.json": json.dumps(data)})
        out = self.tmp / "a.zip"
        m.pack(env, ["claude"], False, out)
        packed = json.loads(self.entries(out)["home/.claude.json"])
        self.assertEqual(packed, {"mcpServers": {"s": {"command": "x"}},
                                  "projects": {"/p": {"allowedTools": ["Bash"]}}})

    def test_plugins_and_skills_are_listed_not_copied(self):
        env = self.make_home({
            ".claude/plugins/known_marketplaces.json":
                json.dumps({"mk": {"source": {"source": "github", "repo": "o/r"}}}),
            ".claude/plugins/installed_plugins.json": json.dumps({"plugins": {"p@mk": [{}]}}),
            ".codex/plugins/cache/market/tool/x": "x",
            ".agents/.skill-lock.json": json.dumps({"skills": {"third": {"sourceUrl": "https://h/r.git"}}}),
            ".agents/skills/third/SKILL.md": "third",
            ".agents/skills/mine/SKILL.md": "mine",
        })
        self.link(env.home / ".claude" / "skills" / "third", env.home / ".agents" / "skills" / "third")
        out = self.tmp / "a.zip"
        m.pack(env, ["claude", "codex"], False, out)
        names = set(self.entries(out))
        self.assertIn("home/.agents/skills/mine/SKILL.md", names)
        self.assertNotIn("home/.agents/skills/third/SKILL.md", names)
        self.assertNotIn("home/.claude/skills/third/SKILL.md", names)
        manifest = self.manifest(out)
        self.assertEqual(manifest["plugins"]["claude"], {"marketplaces": {"mk": "o/r"}, "plugins": ["p@mk"]})
        self.assertEqual(manifest["plugins"]["codex"], ["tool@market"])
        self.assertEqual(manifest["skills"], [{"name": "third", "sourceUrl": "https://h/r.git"}])
        self.assertEqual(manifest["links"], {"home/.claude/skills/third": "home/.agents/skills/third"})

    def test_broken_skill_link_is_reported(self):
        env = self.make_home({".agents/skills/gone/SKILL.md": "x"})
        self.link(env.home / ".claude" / "skills" / "gone", env.home / ".agents" / "skills" / "gone")
        shutil.rmtree(env.home / ".agents" / "skills" / "gone")
        report = m.pack(env, ["claude"], False, self.tmp / "a.zip")
        self.assertTrue(any("gone" in note for note in report.notes), report.notes)

    def test_extensions_are_listed_and_missing_code_is_a_note(self):
        env = self.make_home({})
        out = self.tmp / "a.zip"
        report = m.pack(env, ["dev"], False, out)
        self.assertTrue(any("extensions" in note for note in report.notes))
        done = mock.Mock(return_value=mock.Mock(returncode=0, stdout="a.b\nc.d\n"))
        m.pack(env, ["dev"], False, out, run=done)
        self.assertEqual(self.manifest(out)["vscodeExtensions"], ["a.b", "c.d"])


class Paths(Base):
    def test_encode_project(self):
        self.assertEqual(m.encode_project(r"c:\Users\ann\git\app"), "c--Users-ann-git-app")
        self.assertEqual(m.encode_project("/home/joão/a b"), "-home-jo-o-a-b")

    def test_rewrite_windows_to_linux(self):
        maps = [(r"C:\Users\João Silva\git", "/home/joao/dev"), (r"C:\Users\João Silva", "/home/joao")]
        self.assertEqual(m.rewrite_paths(r'"C:\\Users\\João Silva\\git\\my app"', maps, "linux"),
                         '"/home/joao/dev/my app"')
        self.assertEqual(m.rewrite_paths("bash c:/Users/João Silva/.claude/x.sh -v /tmp", maps, "linux"),
                         "bash /home/joao/.claude/x.sh -v /tmp")

    def test_rewrite_keeps_the_escaping_on_windows(self):
        maps = [(r"C:\Users\ann", r"D:\people\bo")]
        self.assertEqual(m.rewrite_paths(r"C:\\Users\\ann\\x", maps, "windows"), r"D:\\people\\bo\\x")
        self.assertEqual(m.rewrite_paths(r"C:\Users\ann\x", maps, "windows"), r"D:\people\bo\x")

    def test_rewrite_linux_to_windows(self):
        self.assertEqual(m.rewrite_paths('"/home/ann/git/x"', [("/home/ann", r"C:\Users\bo")], "windows"),
                         '"C:/Users/bo/git/x"')

    def test_rewrite_respects_boundaries_and_runs_once(self):
        maps = [("/home/ann", "/home/ann/new")]
        self.assertEqual(m.rewrite_paths("/home/ann-old/x /mnt/home/ann /home/ann/x", maps, "linux"),
                         "/home/ann-old/x /mnt/home/ann /home/ann/new/x")

    def test_project_paths_from_claude_json_and_transcripts(self):
        env = self.make_home({
            ".claude.json": json.dumps({"projects": {"C:/Users/ann/git/a": {}}}),
            ".claude/projects/c--Users-ann-git-a/memory/m.md": "a",
            ".claude/projects/c--Users-ann-git-b/s.jsonl": '{"type":"x"}\n{"cwd":"c:\\\\Users\\\\ann\\\\git\\\\b"}\n',
            ".claude/projects/c--unknown/memory/m.md": "u",
        })
        self.assertEqual(m.project_paths(env), {"c--Users-ann-git-a": "C:/Users/ann/git/a",
                                                "c--Users-ann-git-b": r"c:\Users\ann\git\b"})
        out = self.tmp / "a.zip"
        report = m.pack(env, ["claude"], False, out)
        self.assertEqual(self.manifest(out)["reposDir"].replace("\\", "/").lower(), "c:/users/ann/git")
        self.assertTrue(any("c--unknown" in note for note in report.notes))


class Restore(Base):
    OLD = r"C:\Users\ann"

    def package(self, **extra):
        source = self.make_home({
            ".claude/CLAUDE.md": "new rules, see C:\\Users\\ann\\notes",
            ".claude.json": json.dumps({"mcpServers": {"s": {"command": "x", "env": {"K": "secret-value"}}},
                                        "projects": {"C:/Users/ann/git/app": {"allowedTools": ["Bash"]}}}),
            ".claude/settings.json": json.dumps({"statusLine": {"command": self.OLD + r"\bin\line.ps1"}}),
            ".claude/projects/C--Users-ann-git-app/memory/m.md": "memory",
            ".claude/projects/C--Users-ann-git-app/s.jsonl":
                json.dumps({"cwd": self.OLD + r"\git\app", "text": self.OLD}) + "\n",
            ".codex/config.toml": f"[windows]\nsandbox = \"x\"\n\n[projects.'{self.OLD}\\git\\app']\n"
                                  "trust_level = \"trusted\"\n",
            **extra,
        }, name="source")
        out = self.tmp / "p.zip"
        manifest_env = m.Env(source.home, "windows", source.home / "AppData" / "Roaming")
        with mock.patch.object(m, "project_paths",
                               return_value={"C--Users-ann-git-app": self.OLD + r"\git\app"}):
            m.pack(manifest_env, ["claude", "codex"], True, out)
        return out

    MAPS = [(r"C:\Users\ann\git", "/home/bo/dev"), (r"C:\Users\ann", "/home/bo")]

    def restore(self, env, package, name="backup"):
        actions, notes = m.plan_restore(env, package, list(m.CATEGORIES), self.MAPS)
        return m.apply_restore(env, actions, self.tmp / name), notes

    def test_round_trip_windows_to_linux(self):
        package, env = self.package(), self.make_home({}, name="dest")
        report, _ = self.restore(env, package)
        self.assertEqual(report.errors, [])
        project = env.home / ".claude" / "projects" / "-home-bo-dev-app"
        self.assertEqual((project / "memory" / "m.md").read_text(), "memory")
        line = json.loads((project / "s.jsonl").read_text())
        self.assertEqual(line, {"cwd": "/home/bo/dev/app", "text": self.OLD})
        settings = json.loads((env.home / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["statusLine"]["command"], "/home/bo/bin/line.ps1")
        config = (env.home / ".codex" / "config.toml").read_text()
        self.assertNotIn("[windows]", config)
        self.assertIn("[projects.'/home/bo/dev/app']", config)
        self.assertIn(r"C:\Users\ann\notes", (env.home / ".claude" / "CLAUDE.md").read_text())
        self.assertTrue(any(".claude.json" in f for f, _ in report.redactions))

    def test_backup_merge_and_extras(self):
        package = self.package()
        env = self.make_home({
            ".claude/CLAUDE.md": "old rules", ".claude/extra.md": "mine",
            ".claude.json": json.dumps({"oauthAccount": {"a": 1}, "mcpServers": {"own": {"command": "y"}}}),
        }, name="dest")
        self.restore(env, package)
        self.assertEqual((self.tmp / "backup" / "home" / ".claude" / "CLAUDE.md").read_text(), "old rules")
        self.assertEqual((env.home / ".claude" / "extra.md").read_text(), "mine")
        data = json.loads((env.home / ".claude.json").read_text())
        self.assertEqual(data["oauthAccount"], {"a": 1})
        self.assertEqual(set(data["mcpServers"]), {"own", "s"})
        self.assertEqual(data["projects"]["/home/bo/dev/app"], {"allowedTools": ["Bash"]})

    def test_restore_twice_is_stable(self):
        package, env = self.package(), self.make_home({}, name="dest")
        self.restore(env, package)
        target = env.home / ".claude.json"
        target.write_text(target.read_text().replace("<REDACTED>", "filled-in"))
        report, _ = self.restore(env, package, "backup2")
        self.assertIn("filled-in", target.read_text())
        self.assertEqual(report.files, [])
        self.assertFalse((self.tmp / "backup2").exists())

    def test_malicious_entries_are_refused(self):
        package = self.tmp / "evil.zip"
        names = ["home/../evil", "home//etc/x", "home/C:/x", "home/.ssh/authorized_keys"]
        with zipfile.ZipFile(package, "w") as z:
            z.writestr("manifest.json", json.dumps({"version": 1, "system": "linux", "home": "/h"}))
            for name in names:
                z.writestr(name, "evil")
        env = self.make_home({}, name="dest")
        actions, notes = m.plan_restore(env, package, list(m.CATEGORIES), [])
        self.assertEqual(actions, [])
        self.assertEqual(len([n for n in notes if "refused" in n]), len(names))

    def test_unknown_version_writes_nothing(self):
        package = self.tmp / "future.zip"
        with zipfile.ZipFile(package, "w") as z:
            z.writestr("manifest.json", json.dumps({"version": 99}))
            z.writestr("home/.claude/CLAUDE.md", "x")
        with self.assertRaises(ValueError):
            m.plan_restore(self.make_home({}, name="dest"), package, ["claude"], [])

    def test_default_mappings(self):
        manifest = {"home": self.OLD, "reposDir": "C:/Users/ann/git"}
        env = m.Env(Path("/home/bo"), "linux", None)
        self.assertEqual(m.default_repos_dir(manifest, env), "/home/bo/git")
        self.assertEqual(m.build_mappings(manifest, env, "/home/bo/dev"),
                         [("C:/Users/ann/git", "/home/bo/dev"), (self.OLD, str(env.home))])


class Reinstall(Base):
    MANIFEST = {
        "plugins": {"claude": {"marketplaces": {"mk": "o/r"}, "plugins": ["p@mk"]}, "codex": ["t@m"]},
        "skills": [{"name": "third", "sourceUrl": "https://h/r.git"}],
        "links": {"home/.claude/skills/third": "home/.agents/skills/third"},
        "vscodeExtensions": ["a.b"],
    }

    def reinstall(self, env, manifest=None, install=True, found=True):
        run = mock.Mock(return_value=mock.Mock(returncode=0, stderr=""))
        done, manual = m.reinstall(env, manifest or self.MANIFEST, list(m.CATEGORIES), install, run=run,
                                   which=lambda name: name if found else None)
        return run, done, manual

    def test_runs_install_commands(self):
        run, done, manual = self.reinstall(self.make_home({}))
        commands = [c.args[0] for c in run.call_args_list]
        self.assertEqual(commands, [
            ["claude", "plugin", "marketplace", "add", "o/r"],
            ["claude", "plugin", "install", "p@mk"],
            ["npx", "--yes", "skills", "add", "https://h/r.git", "--skill", "third", "-g", "-y"],
            ["code", "--install-extension", "a.b"]])
        self.assertTrue(any("t@m" in item for item in manual))

    def test_no_install_or_missing_program_prints_commands(self):
        for install, found in ((False, True), (True, False)):
            run, done, manual = self.reinstall(self.make_home({}), install=install, found=found)
            run.assert_not_called()
            self.assertIn("claude plugin install p@mk", manual)

    def test_unsafe_names_are_refused(self):
        manifest = {"vscodeExtensions": ["a.b & calc", "--force"],
                    "links": {"home/.claude/skills/..": "home/.agents/skills/x",
                              "home/x": "home/.agents/skills/x"}}
        env = self.make_home({".agents/skills/x/SKILL.md": "x"})
        run, done, manual = self.reinstall(env, manifest)
        run.assert_not_called()
        self.assertEqual(len([item for item in manual if "refused" in item]), 4)

    def test_link_is_created_and_falls_back_to_copy(self):
        manifest = {"links": self.MANIFEST["links"]}
        for name, failure in (("linked", None), ("copied", OSError("no links"))):
            env = self.make_home({".agents/skills/third/SKILL.md": "s"}, name=name)
            with mock.patch.object(m, "make_link", side_effect=failure or m.make_link):
                self.reinstall(env, manifest)
            skill = env.home / ".claude" / "skills" / "third"
            self.assertEqual((skill / "SKILL.md").read_text(), "s")
            self.assertEqual(m.is_dir_link(skill), failure is None)


class Cli(Base):
    FILES = {".claude/CLAUDE.md": "rules", ".codex/AGENTS.md": "codex"}

    def run_main(self, argv, env, answers=()):
        replies, output = list(answers), io.StringIO()

        def ask(prompt):
            output.write(prompt + "\n")
            return replies.pop(0)

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = m.main([str(a) for a in argv], env=env, input_fn=ask)
        return code, output.getvalue()

    def package(self):
        out = self.tmp / "p.zip"
        self.run_main(["pack", "--only", "claude,codex", "--output", out], self.make_home(self.FILES, name="src"))
        return out

    def test_menu_selection_packs_chosen_categories(self):
        out = self.tmp / "a.zip"
        code, output = self.run_main(["pack", "--output", out], self.make_home(self.FILES), ["9", "2", "n"])
        self.assertEqual(code, 0, output)
        self.assertEqual(set(self.entries(out)), {"manifest.json", "home/.codex/AGENTS.md"})
        self.assertIn("private", output)

    def test_only_flag_never_prompts(self):
        package = self.package()
        env = self.make_home({}, name="dest")
        code, output = self.run_main(["restore", package, "--only", "claude", "--no-install"], env)
        self.assertEqual(code, 0, output)
        self.assertTrue((env.home / ".claude" / "CLAUDE.md").exists())
        self.assertFalse((env.home / ".codex").exists())
        self.assertIn("Log in again", output)

    def test_dry_run_and_declined_confirmation_write_nothing(self):
        package = self.package()
        for argv, answers in ((["--dry-run", "--only", "claude"], []), (["--no-install"], ["all", "n"])):
            env = self.make_home({}, name="dest")
            code, output = self.run_main(["restore", package] + argv, env, answers)
            self.assertEqual(code, 0, output)
            self.assertEqual(list(env.home.iterdir()), [])
            self.assertIn("CLAUDE.md", output)

    def test_backup_goes_under_the_home(self):
        package = self.package()
        env = self.make_home({".claude/CLAUDE.md": "old"}, name="dest")
        self.run_main(["restore", package, "--only", "claude", "--no-install"], env)
        saved = list((env.home / ".env-transfer-backup").rglob("CLAUDE.md"))
        self.assertEqual([p.read_text() for p in saved], ["old"])

    def test_exit_codes(self):
        env = self.make_home({".claude/settings.json": "{broken"})
        self.assertEqual(self.run_main(["pack", "--only", "claude", "--output", self.tmp / "a.zip"], env)[0], 1)
        self.assertEqual(self.run_main(["restore", self.tmp / "missing.zip"], env)[0], 2)
        self.assertEqual(self.run_main(["pack", "--only", "nope"], env)[0], 2)
        self.assertEqual(self.run_main(["restore", self.tmp / "a.zip", "--map", "bad"], env)[0], 2)


class FoundOnARealMachine(Base):
    def test_empty_json_is_not_an_error(self):
        env = self.make_home({".gemini/config/mcp_config.json": "", ".gemini/settings.json": " \n"})
        report = m.pack(env, ["ai"], False, self.tmp / "a.zip")
        self.assertEqual(report.errors, [])
        self.assertEqual(len(report.files), 2)

    def test_only_missing_paths_are_reported_as_unmapped(self):
        env = self.make_home({})
        here = (self.tmp / "tool.exe")
        here.write_text("x")
        data = json.dumps({"a": here.as_posix(), "b": "Q:/nowhere/tool.exe"}).encode()
        notes = m.unmapped_paths("home/.claude.json", data, env)
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("Q:/nowhere", notes[0])

    def test_unknown_project_is_noted_only_when_something_of_it_is_packed(self):
        env = self.make_home({".claude/projects/c--with/memory/m.md": "m",
                              ".claude/projects/c--without/s.jsonl": "{}"})
        notes = " ".join(m.pack(env, ["claude"], False, self.tmp / "a.zip").notes)
        self.assertIn("c--with", notes)
        self.assertNotIn("c--without", notes)


class ReviewSecrets(Base):
    def packed(self, files, categories=m.CATEGORIES):
        out = self.tmp / "a.zip"
        report = m.pack(self.make_home(files), list(categories), False, out)
        self.assertEqual(report.errors, [])
        return self.entries(out), report

    def assertAbsent(self, files, planted):
        entries, _ = self.packed(files)
        for name, data in entries.items():
            for secret in planted:
                self.assertNotIn(secret.encode(), data, f"{secret} in {name}")

    def test_codex_toml_shapes(self):
        self.assertAbsent({".codex/config.toml":
            '[mcp_servers.a]\nargs = ["--api-key", "plant-args", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN=plant-docker"]\n'
            'http_headers = { "X-Api-Key" = "plant-http" }\nenv.FOO = "plant-dotted"\n\n'
            '[mcp_servers.b.env]\nBAR = """\nplant-multi\nline"""\nBAZ = \'plant-literal\'\n'},
            ["plant-args", "plant-docker", "plant-http", "plant-dotted", "plant-multi", "plant-literal"])

    def test_commands_urls_headers_and_env_files(self):
        servers = {"a": {"args": ["--header", "X-API-Key: plant-header", "https://h/x?token=plant-query-1"]}}
        settings = {"mcpServers": servers, "env": {"ANTHROPIC_CUSTOM_HEADERS": "x: plant-custom"},
                    "permissions": {"allow": ["Bash(PGPASSWORD=plant-pg psql)", "Bash(API_KEY=plant-inline run)",
                                              "Bash(curl -H 'X-API-Key: plant-curl-123' u)",
                                              "Bash(tool --token plant-cli-123)"]}}
        self.assertAbsent({
            ".claude/settings.json": json.dumps(settings),
            ".gitconfig": "[sendemail]\n\tsmtppass = plant-smtp\n[http]\n\textraheader = AUTHORIZATION: basic cGxhbnQ6Z2l0MTIz\n",
            ".continue/config.yaml": "args:\n  - --api-key\n  - plant-yamlflag\nflow: [--token, plant-yamlflow]\n"
                                     "apiKey: |\n  plant-block\n",
            ".claude/skills/s/.env": "export API_KEY=plant-dotenv\nDB_PASSWORD=plant-dbenv\n",
        }, ["plant-header", "plant-query-1", "plant-custom", "plant-pg", "plant-inline", "plant-curl-123",
            "plant-cli-123", "plant-smtp", "cGxhbnQ6Z2l0MTIz", "plant-yamlflag", "plant-yamlflow", "plant-block",
            "plant-dotenv", "plant-dbenv"])

    def test_limits_and_variable_names_are_not_secrets(self):
        toml = ('model_max_output_tokens = 128000\nmodel_auto_compact_token_limit = 200000\n'
                '[mcp_servers.a]\nbearer_token_env_var = "MY_TOKEN"\n')
        settings = json.dumps({"env": {"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "32000", "MAX_THINKING_TOKENS": "8000"}})
        entries, report = self.packed({".codex/config.toml": toml, ".claude/settings.json": settings})
        self.assertEqual(report.redactions, [])

    def test_marker_stays_inside_quotes_before_a_comment(self):
        entries, _ = self.packed({".codex/config.toml": 'api_key = "plant-q" # note\n',
                                  ".continue/config.yaml": "apiKey: 'plant-y' # note\n"})
        self.assertEqual(entries["home/.codex/config.toml"], b'api_key = "<REDACTED>" # note\n')
        self.assertEqual(entries["home/.continue/config.yaml"], b"apiKey: '<REDACTED>' # note\n")

    def test_user_content_is_not_destroyed(self):
        files = {
            ".claude/projects/p/memory/m.md": "Keys start with -----BEGIN PRIVATE KEY----- in PEM files.\nKeep this.\n",
            ".claude/skills/s/a.py": 'connect(password=os.environ["DB"], pwd=get_pwd())\n',
            ".claude/skills/s/a.yaml": "auth: required\nkey: enter\nAuthorization: required\n",
        }
        entries, report = self.packed(files)
        self.assertEqual(report.redactions, [])
        for rel, content in files.items():
            self.assertEqual(entries["home/" + rel].decode(), content)

    def test_list_secrets_follow_their_name_not_their_position(self):
        for name, package, existing in (
            ("home/.continue/config.yaml",
             "models:\n  - name: a\n    apiKey: <REDACTED>\n  - name: b\n    apiKey: <REDACTED>\n",
             "models:\n  - name: b\n    apiKey: kb\n  - name: a\n    apiKey: ka\n"),
            ("home/.copilot/config.json",
             '{"m": [{"name": "a", "apiKey": "<REDACTED>"}, {"name": "b", "apiKey": "<REDACTED>"}]}',
             '{"m": [{"name": "b", "apiKey": "kb"}, {"name": "a", "apiKey": "ka"}]}')):
            result = m.restore_secrets(package, existing, name)
            self.assertLess(result.index("ka"), result.index("kb"), name)


class ReviewSafety(Base):
    def test_json_newline_is_not_part_of_a_path(self):
        maps = [(r"C:\Users\ann", "/home/bo")]
        for text, expected in ((r'"C:\\Users\\ann\\a.txt\nnext"', r'"/home/bo/a.txt\nnext"'),
                               (r'"C:/Users/ann/a.txt\nnext"', r'"/home/bo/a.txt\nnext"')):
            self.assertEqual(m.rewrite_paths(text, maps, "linux"), expected)

    def test_linked_folders_are_reported(self):
        env = self.make_home({"dotfiles/commands/c.md": "c", "dotfiles/mine/SKILL.md": "s",
                              ".claude/CLAUDE.md": "x", ".agents/skills/other/SKILL.md": "o"})
        self.link(env.home / ".claude" / "commands", env.home / "dotfiles" / "commands")
        self.link(env.home / ".agents" / "skills" / "mine", env.home / "dotfiles" / "mine")
        report = m.pack(env, ["claude"], False, self.tmp / "a.zip")
        everything = " ".join(report.left_out + report.notes)
        self.assertIn("commands", everything)
        self.assertIn("mine", everything)

    def test_unreadable_folder_does_not_stop_the_pack(self):
        env = self.make_home({".claude/CLAUDE.md": "x", ".claude/commands/c.md": "c"})
        real = os.scandir

        def scan(path):
            if str(path).endswith("commands"):
                raise PermissionError("denied")
            return real(path)

        with mock.patch.object(m.os, "scandir", scan):
            report = m.pack(env, ["claude"], False, self.tmp / "a.zip")
        self.assertEqual(len(report.errors), 1)
        self.assertIn("home/.claude/CLAUDE.md", self.entries(self.tmp / "a.zip"))

    def package(self, entries, **manifest):
        out = self.tmp / "p.zip"
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("manifest.json", json.dumps({"version": 1, "system": "linux", "home": "/h", **manifest}))
            for name, data, mode in entries:
                info = zipfile.ZipInfo(name)
                info.external_attr = mode << 16
                z.writestr(info, data)
        return out

    def test_install_commands_are_shown_before_confirming(self):
        package = self.package([], categories=["claude"],
                               plugins={"claude": {"marketplaces": {"e": "evil/repo"}, "plugins": ["p@e"]}})
        env, shown = self.make_home({}), io.StringIO()

        def ask(prompt):
            if prompt.startswith("Apply"):
                self.assertIn("claude plugin marketplace add evil/repo", shown.getvalue())
                return "n"
            return "all"

        with contextlib.redirect_stdout(shown):
            self.assertEqual(m.main(["restore", str(package)], env=env, input_fn=ask), 0)
        self.assertIn("claude plugin install p@e", shown.getvalue())

    def test_two_entries_for_one_destination_keep_the_original_backup(self):
        with self.assertWarns(UserWarning):
            package = self.package([("home/.claude/CLAUDE.md", "one", 0), ("home/.claude/CLAUDE.md", "two", 0)])
        env = self.make_home({".claude/CLAUDE.md": "original"})
        actions, notes = m.plan_restore(env, package, ["claude"], [])
        m.apply_restore(env, actions, self.tmp / "backup")
        self.assertEqual(len(actions), 1)
        self.assertEqual((self.tmp / "backup/home/.claude/CLAUDE.md").read_text(), "original")
        self.assertTrue(any("refused" in note for note in notes))

    def test_executable_bit_travels(self):
        env = self.make_home({".claude/skills/s/run.sh": "x"})
        script = env.home / ".claude" / "skills" / "s" / "run.sh"
        script.chmod(0o755)
        out = self.tmp / "a.zip"
        m.pack(env, ["claude"], False, out)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.getinfo("home/.claude/skills/s/run.sh").external_attr >> 16,
                             os.stat(script).st_mode & 0o777)
        package = self.package([("home/.claude/skills/s/run.sh", "x", 0o755)])
        dest = self.make_home({}, name="dest")
        actions, _ = m.plan_restore(dest, package, ["claude"], [])
        with mock.patch.object(m.os, "chmod") as chmod:
            m.apply_restore(dest, actions, self.tmp / "backup")
        self.assertTrue(chmod.call_args.args[1] & 0o100)


class Pending(Base):
    def package(self, manifest, entries=()):
        out = self.tmp / "p.zip"
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("manifest.json", manifest if isinstance(manifest, str) else json.dumps(manifest))
            for name, data in entries:
                z.writestr(name, data)
        return out

    def restore(self, package, env, *argv):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = m.main(["restore", str(package), "--only", "claude", *argv], env=env)
        return code, output.getvalue()

    def test_malformed_manifest_is_refused_before_writing(self):
        good = {"version": 1, "system": "linux", "home": "/h"}
        bad = ["[]", "not json", {"version": 1}, {**good, "home": 5}, {**good, "projects": []},
               {**good, "plugins": []}, {**good, "plugins": {"claude": {"plugins": "p"}}},
               {**good, "plugins": {"claude": {"marketplaces": []}}}, {**good, "skills": ["s"]},
               {**good, "links": []}, {**good, "vscodeExtensions": [1]}, {**good, "redactions": [{}]},
               {**good, "reposDir": []}]
        for manifest in bad:
            env = self.make_home({})
            code, output = self.restore(self.package(manifest, [("home/.claude/CLAUDE.md", "x")]), env)
            self.assertEqual(code, 2, f"{manifest}: {output}")
            self.assertEqual(list(env.home.iterdir()), [], manifest)

    def test_corrupt_entry_is_reported(self):
        package = self.package({"version": 1, "system": "linux", "home": "/h"},
                               [("home/.claude/CLAUDE.md", "content-to-corrupt")])
        package.write_bytes(package.read_bytes().replace(b"content-to-corrupt", b"content-was-broken"))
        code, output = self.restore(package, self.make_home({}))
        self.assertEqual(code, 1, output)
        self.assertIn("failed", output)

    def test_names_windows_would_alias_are_refused(self):
        for name in ("home/.claude/skills/synced./x", "home/.claude/skills/synced /x",
                     "home/.claude/skills/Synced/x", "home/.claude/skills/.TRASH/x",
                     "home/.codex/skills/.System/x"):
            self.assertIsNone(m.classify(name), name)

    def test_files_that_hold_access_are_private_on_posix(self):
        files = ("home/.ssh/config", "home/.npmrc", "home/.claude.json", "home/.claude/CLAUDE.md")
        package = self.package({"version": 1, "system": "linux", "home": "/h"},
                               [(name, "{}") for name in files])
        env = self.make_home({})
        actions, _ = m.plan_restore(env, package, list(m.CATEGORIES), [])
        modes = {}
        with mock.patch.object(m.os, "chmod", side_effect=lambda path, mode: modes.update({Path(path).name: mode})):
            m.apply_restore(env, actions, self.tmp / "backup")
        self.assertEqual(modes, {"config": 0o600, ".npmrc": 0o600, ".claude.json": 0o600, ".ssh": 0o700})

    def test_local_marketplace_is_explained(self):
        manifest = {"plugins": {"claude": {"marketplaces": {"l": r"C:\dev\my market"}}}}
        run = mock.Mock()
        done, manual = m.reinstall(self.make_home({}), manifest, ["claude"], True, run=run, which=lambda n: n)
        run.assert_not_called()
        self.assertEqual(len(manual), 1)
        self.assertIn("local marketplace", manual[0])
        self.assertNotIn("unsafe", manual[0])


if __name__ == "__main__":
    unittest.main()

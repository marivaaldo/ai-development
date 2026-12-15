# Codex / Copilot CLI — Provider Reference

## Installing skills

Skills are referenced via the `skill` tool in Copilot CLI.
Skills are auto-discovered from installed plugins.

## Tool name mapping

| Generic action   | Copilot CLI tool  |
|------------------|-------------------|
| Read a file      | `read_file`       |
| Edit a file      | `edit_file`       |
| Write a new file | `write_file`      |
| Run a command    | `run_command`     |
| Search files     | `search_files`    |

## Notes

- The `skill` tool works the same as Claude Code's `Skill` tool
- Skills invoke before any response or action

## Delegation (`model-delegate`)

Worker: no subagent channel is assumed. Use `channel: headless` with the CLI in non-interactive mode and a cheaper model, or `subagent` if your setup supports per-agent models; verify against your installed version.

### Enforcement hook

The guard is `scripts/delegate-guard.sh`, installed next to `skill.md`. Hook registration is manual: the installer never edits harness settings.

Codex reads files through shell commands, so only the shell tool needs the guard. Add to `~/.codex/config.toml` (global) or `<repo>/.codex/config.toml` (project):

```toml
[[hooks.PreToolUse]]
matcher = "^Bash$"

[[hooks.PreToolUse.hooks]]
type = "command"
command = "$HOME/.codex/skills/model-delegate/scripts/delegate-guard.sh --style json-deny"
```

`--style json-deny` makes the guard answer with a deny decision on stdout instead of exit code 2. The deny format comes from a third-party integration guide, not the core OpenAI reference, so **verify it against the current Codex hooks docs**. Keep the hook synchronous: an async hook cannot block a call.

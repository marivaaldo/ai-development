# Claude Code — Provider Reference

## Installing skills

The installer copies each skill to two locations:

| Path | How it works |
|------|-------------|
| `~/.claude/commands/<name>.md` | Native slash command (`/<name>`), no plugin needed |
| `~/.claude/skills/<name>/skill.md` | Discovered by superpowers `Skill` tool |

For project-local install, replace `~/` with the project root.

## Tool name mapping

| Generic action   | Claude Code tool  |
|------------------|-------------------|
| Read a file      | `Read`            |
| Edit a file      | `Edit`            |
| Write a new file | `Write`           |
| Run a command    | `Bash`            |
| Search files     | `Glob` / `Grep`   |

## Notes

- With superpowers: invoke via `Skill` tool or `/<name>` slash command
- Without superpowers: invoke via `/<name>` slash command only

## Delegation (`model-delegate`)

Worker: native subagents with per-agent model selection (`channel: subagent`, `worker_model: haiku`). Headless alternative: the `claude` CLI in non-interactive mode; verify flags for your installed version.

### Enforcement hook

The guard is `scripts/delegate-guard.sh`, installed next to `skill.md`. Hook registration is manual: the installer never edits harness settings.

Add to `~/.claude/settings.json` (global) or `.claude/settings.json` (project):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Read|Bash",
        "hooks": [
          { "type": "command", "command": "$HOME/.claude/skills/model-delegate/scripts/delegate-guard.sh" }
        ]
      }
    ]
  }
}
```

For a project install use `"$CLAUDE_PROJECT_DIR/.claude/skills/model-delegate/scripts/delegate-guard.sh"`. Exit code 2 blocks the call and sends stderr to the agent.

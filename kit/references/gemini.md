# Gemini CLI — Provider Reference

## Installing skills

Skills are loaded via `GEMINI.md` or the `activate_skill` tool.
Place skill content where `GEMINI.md` can reference it.

## Tool name mapping

| Generic action   | Gemini CLI tool        |
|------------------|------------------------|
| Read a file      | `read_file`            |
| Edit a file      | `replace_in_file`      |
| Write a new file | `write_file`           |
| Run a command    | `run_shell_command`    |
| Search files     | `find_files` / `grep`  |

## Notes

- Gemini CLI loads skill metadata at session start
- Full skill content is activated on demand via `activate_skill`

## Delegation (`model-delegate`)

Worker: no subagent channel is assumed. Use `channel: headless` with the Gemini CLI in non-interactive mode and a cheaper model; verify flags and model names for your installed version.

### Enforcement hook

The guard is `scripts/delegate-guard.sh`, installed next to `skill.md` (on Windows, `scripts/delegate-guard.ps1`). Hook registration is manual: the installer never edits harness settings.

Add to `~/.gemini/settings.json` (global) or `.gemini/settings.json` (project):

```json
{
  "hooks": {
    "BeforeTool": [
      {
        "matcher": "read_file|run_shell_command",
        "hooks": [
          { "name": "model-delegate-guard", "type": "command", "command": "$HOME/.gemini/skills/model-delegate/scripts/delegate-guard.sh" }
        ]
      }
    ]
  }
}
```

Per the Gemini CLI hooks reference, exit code 2 blocks the tool and stderr is sent to the agent as the reason. Hook field names have changed between releases: **verify this snippet against the docs for your installed version** before relying on it.

On Windows, keep the same structure and replace the `command` value with:

```json
"command": "powershell -NoProfile -ExecutionPolicy Bypass -File \"$HOME/.gemini/skills/model-delegate/scripts/delegate-guard.ps1\""
```

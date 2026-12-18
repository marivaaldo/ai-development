# Windsurf — Provider Reference

## Directory structure

| Scope   | Path |
|---------|------|
| Project | `.windsurf/` |
| Global  | `~/.codeium/windsurf/` |

Skills, workflows (commands), and other configuration live inside these directories.

## Installing skills

### Project-scoped

Place skill files at:

```
.windsurf/skills/<skill-name>/skill.md
```

Use the install script to do this automatically:

```bash
./scripts/install.sh --provider windsurf --scope project --skill adr-writer
```

### Global (available in all workspaces)

Place skill files at:

```
~/.codeium/windsurf/skills/<skill-name>/skill.md
```

Pass `--scope global` to the install script:

```bash
./scripts/install.sh --provider windsurf --scope global --skill adr-writer
```

## Workflows (commands)

Windsurf uses **workflows** instead of slash commands. Place workflow files at:

- Project: `.windsurf/workflows/<workflow-name>.md`
- Global: `~/.codeium/windsurf/workflows/<workflow-name>.md`

## Tool name mapping

| Generic action   | Windsurf / Cascade tool |
|------------------|-------------------------|
| Read a file      | `read_file`             |
| Edit a file      | `edit_file`             |
| Write a new file | `write_file`            |
| Run a command    | `run_command`           |
| Search files     | `search_files`          |

## Notes

- Skill content is provider-agnostic; no changes to `skill.md` are needed

## Delegation (`model-delegate`)

Worker: no subagent or headless channel is assumed, so `channel: none` is the default and the skill falls back to targeted reads. Configure `headless` only if you have a CLI that can run a cheaper model. The same applies to Devin for Terminal's desktop Cascade, which uses the same hook schema.

### Enforcement hook

The guard is `scripts/delegate-guard.sh`, installed next to `skill.md` (on Windows, `scripts/delegate-guard.ps1`). Hook registration is manual: the installer never edits harness settings.

Windsurf hooks are keyed by event name; exit code 2 from a `pre_*` hook blocks the action. Add to your Windsurf hooks file (user-level and workspace-level locations are both supported; **confirm the exact path in the Windsurf hooks docs**):

```json
{
  "hooks": {
    "pre_read_code": [
      { "command": "$HOME/.codeium/windsurf/skills/model-delegate/scripts/delegate-guard.sh" }
    ],
    "pre_run_command": [
      { "command": "$HOME/.codeium/windsurf/skills/model-delegate/scripts/delegate-guard.sh" }
    ]
  }
}
```

The guard looks for `tool_info.file_path` and `tool_info.command_line`. Those key names were not confirmed against the official stdin schema: **log one real hook payload and check them** before trusting the guard. Hooks do not run while a workspace is in Restricted Mode.

On Windows, keep the same events and use the `powershell` key with the PowerShell script (**confirm the key name in the Windsurf hooks docs**):

```json
{ "powershell": "powershell -NoProfile -ExecutionPolicy Bypass -File \"$HOME/.codeium/windsurf/skills/model-delegate/scripts/delegate-guard.ps1\"" }
```

# ai-development

A collection of skills, prompts, templates, and patterns for AI-first projects — provider-agnostic (Claude Code, Gemini CLI, Codex, Copilot CLI).

This is not a framework. It is a kit you adopt into your own project, taking only what you need.

## Quick start

**1. Scaffold a new project:**
```bash
git clone <repo-url> ai-development
./ai-development/scripts/init.sh /path/to/your/project
```

**2. Install skills** for your AI provider:
```bash
./ai-development/scripts/install.sh
```
The script detects installed providers, asks which skill to install, and whether to install globally or per-project. Manual reference: `kit/references/`.

**3. Start small.** Open `docs/guide.md` and follow Phase 0 — README, glossary, specs, and ADRs are all you need to begin.

## Moving to another machine

`scripts/env-transfer.py` packs the global, unversioned setup of your AI assistants and development tools into a
zip, and restores it on another machine (Windows, Linux or macOS). It needs Python 3.9 or later.

```bash
python scripts/env-transfer.py pack                  # asks what to include
python scripts/env-transfer.py restore env-*.zip     # shows the plan and asks before writing
```

| Flag | Effect |
|------|--------|
| `--only claude,codex,ai,dev` | Choose the categories and ask nothing |
| `--history` | `pack`: include conversation history |
| `--output FILE` | `pack`: where to write the package |
| `--map OLD=NEW` | `restore`: map a folder that moved (repeatable) |
| `--dry-run` | `restore`: show the plan and stop |
| `--no-install` | `restore`: print the plugin, skill and extension commands instead of running them |

On Windows, give `restore` the file name in full: PowerShell does not expand `env-*.zip`.

**Secrets.** Credential files and SSH private keys are never packed, and tokens found inside configuration are
replaced by `<REDACTED>`; `restore` keeps the value the machine already has and lists what is left to fill in.
Detection is by pattern, so a secret written in free text can be missed: treat the package as private.

**Safety.** `restore` copies every file it changes to `~/.env-transfer-backup/`. Close the AI tools first.

The plan shown by `restore` includes the install commands the package asks for; read them before applying, and
restore only packages you made. Linked folders are reported, not followed.

Per-repository files are not included. Tests: `python -m unittest discover -s scripts/tests`.

---

## Contents

| Folder      | Purpose                                            |
|-------------|----------------------------------------------------|
| `kit/`      | Reusable skills, prompts, templates, references    |
| `docs/`     | Guides and patterns (ADR, skills, adoption)        |
| `example/`  | Live example of the recommended project structure  |
| `scripts/`  | Automation (project init, ADR index generation)    |

## How to adopt

**Manual copy:** Clone and copy what you need from `kit/` and `example/`

**Script:**
```bash
./scripts/init.sh /path/to/your/project
```

**Git submodule:**
```bash
git submodule add <repo-url> ai-development
```

## Supported providers

Skills work with: **Claude Code · Gemini CLI · Codex · Copilot CLI · Windsurf**

See `kit/references/` for provider-specific installation instructions.

## Recommended project structure

See `docs/guide.md` for the full AI-first project evolution guide and `example/` for a working reference.

## When to create each folder

Don't create structure you don't need yet. Use this as a guide:

| Folder         | Create when                                      |
|----------------|--------------------------------------------------|
| `README`       | ✅ Always — day one                              |
| `docs/`        | ✅ Always — day one                              |
| `glossary/`    | ✅ Always — define your domain terms early       |
| `specs/`       | ✅ Always — before implementing any feature      |
| `adr/`         | ✅ Always — record decisions as they happen      |
| `architecture/`| 🟡 Soon — once the system shape is clear         |
| `skills/`      | 🟡 When you find yourself repeating AI prompts   |
| `runbooks/`    | 🟡 When you have recurring operational tasks     |
| `workflows/`   | 🔵 When development processes have stabilized    |
| `rag/`         | 🔵 When you have a large, queryable knowledge base |
| `agents/`      | 🔵 After workflows are defined and working       |
| `mcp/`         | 🔵 When you need AI to integrate with external systems |

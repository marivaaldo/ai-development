
## Delegation settings

Use the `model-delegate` skill to keep the main context small. **Edit the values below.** No subagent or headless channel is assumed for Windsurf, so delegation is off until you configure one.

- `worker_model`: `<none>`
- `channel`: `none` (fallback: search first, then read only the relevant line ranges). Set `headless` and fill in `headless_command` if you have a CLI that can run a cheaper model non-interactively.
- `headless_command`: `<unset>`

Rules:

- Before reading a file over ~350 lines, read only the relevant line ranges instead of the whole file. If a worker channel is configured, delegate the read to it.
- Never delegate files you are about to edit, secrets, or work that needs architectural or security judgment.
- Verify delegated line numbers, values, and generated code before relying on them. Run tests and lint on generated files.

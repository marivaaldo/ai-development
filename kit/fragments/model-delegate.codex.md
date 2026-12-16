
## Delegation settings

Use the `model-delegate` skill to keep the main context small. Edit the values below to change the worker.

- `worker_model`: `gpt-5.1-codex-mini` (list the models your account offers with `codex debug models`)
- `channel`: `headless` (run `codex exec` non-interactively with the worker model and capture stdout)
- `headless_command` (reads): `MODEL_DELEGATE_GUARD=off codex exec --sandbox read-only -m gpt-5.1-codex-mini - < "$PROMPT_FILE"`
- `headless_command` (writes, limited to the workspace): `MODEL_DELEGATE_GUARD=off codex exec --sandbox workspace-write -m gpt-5.1-codex-mini - < "$PROMPT_FILE"`

Rules:

- Before reading a file over ~350 lines, or answering a question across 3+ files, delegate the read to the worker instead of loading the files yourself.
- Before writing tests, config, stubs, or other boilerplate that is mostly predictable from an existing file, delegate the first draft to the worker.
- Never delegate files you are about to edit, secrets, or work that needs architectural or security judgment.
- Verify delegated line numbers, values, and generated code before relying on them. Run tests and lint on generated files.

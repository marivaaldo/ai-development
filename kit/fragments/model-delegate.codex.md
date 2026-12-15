
## Delegation settings

Use the `model-delegate` skill to keep the main context small. **Edit the values below** to match what your account and CLI version offer; they are placeholders, not verified defaults.

- `worker_model`: `<cheapest fast model you have access to>`
- `channel`: `headless` (run the Codex/Copilot CLI non-interactively with the worker model and capture stdout). Use `subagent` if your setup supports per-agent models, or `none` to disable delegation.
- `headless_command`: `<working command for your installed version, prompt passed via stdin or file>`

Rules:

- Before reading a file over ~350 lines, or answering a question across 3+ files, delegate the read to the worker instead of loading the files yourself.
- Before writing tests, config, stubs, or other boilerplate that is mostly predictable from an existing file, delegate the first draft to the worker.
- Never delegate files you are about to edit, secrets, or work that needs architectural or security judgment.
- Verify delegated line numbers, values, and generated code before relying on them. Run tests and lint on generated files.

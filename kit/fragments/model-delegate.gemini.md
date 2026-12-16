
## Delegation settings

Use the `model-delegate` skill to keep the main context small. Edit the values below to change the worker.

- `worker_model`: `gemini-2.5-flash` (use `gemini-2.5-flash-lite` for the cheapest option on simple reads)
- `channel`: `headless` (run the Gemini CLI non-interactively with the worker model and capture stdout)
- `headless_command`: `MODEL_DELEGATE_GUARD=off gemini -m gemini-2.5-flash -p "Follow the instructions on stdin." < "$PROMPT_FILE"`

Rules:

- Before reading a file over ~350 lines, or answering a question across 3+ files, delegate the read to the worker instead of loading the files yourself.
- Before writing tests, config, stubs, or other boilerplate that is mostly predictable from an existing file, delegate the first draft to the worker.
- Never delegate files you are about to edit, secrets, or work that needs architectural or security judgment.
- Verify delegated line numbers, values, and generated code before relying on them. Run tests and lint on generated files.

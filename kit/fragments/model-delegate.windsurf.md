
## Delegation settings

Use the `model-delegate` skill to keep the main context small. Edit the values below to change the worker.

Windsurf has no per-call worker model and no headless CLI, so there is no separate worker to call. The skill runs its fallback (search first, then read only the relevant line ranges), and the worker model applies when you pick it in the Cascade model selector.

- `worker_model`: `SWE-1.5` (fast in-house model; select it in Cascade for read-heavy sessions)
- `channel`: `none`

Rules:

- Before reading a file over ~350 lines, read only the relevant line ranges instead of the whole file.
- Never delegate files you are about to edit, secrets, or work that needs architectural or security judgment.
- Verify line numbers, values, and generated code before relying on them. Run tests and lint on generated files.

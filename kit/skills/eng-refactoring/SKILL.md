---
name: eng-refactoring
description: Restructures existing code without changing its behaviour. Use when asked to extract, move, split, unify, deduplicate or reorganise functions, classes or modules. Not for adding features or fixing bugs.
providers:
  claude: native
  gemini: see kit/references/gemini.md
  codex: see kit/references/codex.md
  windsurf: see kit/references/windsurf.md
---

# Refactoring

Behaviour is the contract: outputs, errors and their messages, side effects and their order.

## 1. Know what protects you
Before editing, list the behaviour you are about to move and find the test that would fail if each part
changed. Passing tests say nothing about behaviour they never assert. Where there is none, add a test that
pins the current behaviour, and run it before the change.

## 2. Move one thing
One responsibility per step, checks after each step. No renames, fixes or improvements mixed into a move.
A bug found on the way is reported, not fixed: fixing it changes behaviour.
Where two copies differ, keep the difference and say so.

## 3. Leave nothing behind
Delete the scripts and scratch files you created. Check the status of the working tree for untracked files.
If you cannot delete one, say which.

## 4. Report
- What moved, and what deliberately stayed.
- Behaviour covered by tests, and behaviour you changed or moved that no test asserts.
- Checks run, and checks you could not run.

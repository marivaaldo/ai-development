---
name: eng-code-writing
description: Guides adding or changing code so that it reuses what exists, lands in the right place and stays within the request. Use when implementing a feature, fixing a bug or changing behaviour. Not for review or behaviour-preserving refactoring.
providers:
  claude: native
  gemini: see kit/references/gemini.md
  codex: see kit/references/codex.md
  windsurf: see kit/references/windsurf.md
---

# Code Writing

Project instructions and neighbouring code override this skill.

## 1. Search before writing
For each piece of logic you are about to write (encoding, parsing, formatting, validation, retry), search
the whole repository for it first, including layers other than the one you are editing. Search for what it
does: the constants, format bytes and protocol terms, not only the function name you would have chosen.
If it exists, use it. If layering forbids calling it, say so and name the original.

## 2. Decide where it goes
Put code with the code that changes for the same reason. A file already being long is not a place to add one
more unrelated responsibility.

## 3. Stay inside the request
The area the request names is the boundary. If the same change seems to apply outside it, list those places
and leave them unchanged.

## 4. Prove it
Run the project's tests and checks and show the result. Name any check you could not run.

## 5. Readability pass
Only after the checks pass, read your own diff once more for readability, using
`references/readability.md`. Then run the checks again if you changed anything.

## 6. Report
What changed, what you reused, what you found outside the request, and checks run or skipped.

---
name: eng-code-quality-review
description: Reviews existing code for structure or readability, one lens per run, without changing it. Use when asked about structural problems, maintainability, large files, mixed responsibilities, duplication, coupling, naming or comments. Not for finding bugs or security issues.
providers:
  claude: native
  gemini: see kit/references/gemini.md
  codex: see kit/references/codex.md
  windsurf: see kit/references/windsurf.md
---

# Code Quality Review

Read-only. Report findings; do not edit files.

The value of this review is that it looks at one thing. A bug list mixed into a structure review buries
the structure, and structure is what was asked for.

## 1. Choose one lens and read only its file

| Request is about | Read |
|---|---|
| structure, file size, responsibilities, duplication, coupling, layering | `references/structure.md` |
| names, comments, docstrings | `references/readability.md` |

If both or neither fit, ask which one.

## 2. Read the project's rules

Project instructions, neighbouring code and linter configuration override this skill.
Leave anything the linter or formatter enforces to them.

## 3. Find, verify, filter

1. **Find** every candidate within the lens, including doubtful ones.
2. **Verify** each against the code. Check claims about callers or duplicates by searching.
3. **Filter** out what you cannot point to, and what has no cost today or on the next likely change.

## 4. Report

Most valuable first. Every finding has all four parts:

    N. Short title — path/to/file.ext:LINE (or LINE-LINE)
    Problem: what is wrong and what it costs
    Change: the smallest change that fixes it
    Price: risk, files and callers touched, tests needed

Then, only if you noticed any, a section **Outside this lens**: bugs or other problems, one line each with
`file:line`, at most five, not analysed.

End with what you read and what you did not. If nothing is worth changing, say that.

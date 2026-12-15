# Readability lens

The question: will the next reader understand this correctly?

## In the lens
- Names that mislead, then names that are vague. One term per concept.
- Comments and docstrings that no longer match the code. Verify before claiming it.
- Comments that restate the code or narrate its history instead of explaining why it is this way.
- A missing comment only where a reader would likely "fix" something deliberate.

## Outside the lens
Casing and line length (the linter's job), bugs, structure, translation.

Group findings that are the same problem into one, listing every line.

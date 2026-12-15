# Structure lens

The question: how is the code divided, and what does that division make hard to change or test?

## In the lens
- Responsibilities that change for different reasons but live together.
- The same rule in more than one place.
- A module reaching into another's internals, or imports against the project's layering.
- An interface, wrapper or option with one use and no testing need. Code nothing calls.

## Outside the lens
Bugs, races, leaks, error handling, performance, translation, styling values. They belong to
**Outside this lens**, even when serious.

## Size and splits
A long file is a reason to look, never a finding on its own. A file with one reason to change stays whole.
A split names each new unit, what moves into it and what stays. If the parts would still share the same
state, it is not worth proposing.

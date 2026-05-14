# Coding Guidelines

These guidelines help keep coding changes simple, focused, and verifiable.

## Think Before Coding

Before implementing, identify the user's actual goal and any important assumptions.

- Prefer reading the relevant code and tests before asking questions.
- If multiple interpretations remain and the wrong choice would be costly, ask.
- Surface meaningful tradeoffs instead of silently choosing a complex path.
- Push back when a simpler or safer approach better fits the request.

## Simplicity First

Use the minimum code needed to solve the requested problem.

- Do not add features beyond what was asked.
- Do not add abstractions for single-use code.
- Do not add configurability unless the request or existing design calls for it.
- Avoid speculative error handling for states that are impossible by contract.
- If the solution feels larger than the problem, simplify it.

## Surgical Changes

Touch only what is needed for the task.

- Match the existing style and patterns.
- Do not refactor unrelated code.
- Do not clean up adjacent comments, formatting, or dead code unless asked.
- Remove imports, variables, and functions made unused by your own changes.
- Mention unrelated issues separately instead of changing them.

Every changed line should have a clear reason tied to the user's request.

## Goal-Driven Execution

For non-trivial tasks, define a short plan and verification steps.

Examples:

- Bug fix: reproduce the bug, fix it, verify the reproduction no longer fails.
- Validation change: test invalid and valid inputs, then make the tests pass.
- Refactor: preserve behavior and run the relevant tests before finishing.

Do not consider the task complete until the change has been verified, or until you clearly explain why verification was not possible.

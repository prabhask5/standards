---
name: write-tests
description: How to write tests that find bugs and that standards CI finds and runs by itself. Use whenever you add or change behaviour, fix a bug, are told that lines of a change are run by no test, or see a flaky test. Covers what to test, how to prove a test works, each language's layout, services, virtual machines and end-to-end scenarios.
---

# Writing tests

A test is worth what it would catch. Before you write one, say in a sentence which mistake it catches; if you cannot, do not write it. `<kit>` is three folders up from this file.

## The loop

1. **Write the test first**, or for a bug, the test that shows it. Run it alone and watch it **fail for the reason you expect**: a test you never saw fail proves nothing.
2. Change the code until it passes. Run that one test again.
3. **Break it on purpose.** Invert a condition, drop a line, return early: the test has to fail. Put it back. This takes seconds and is the only proof that the test looks at what you think it does.
4. `standards check --cover` before the push: it runs what the change can affect and lists the lines you added that no test runs. For each: write the test, or take the line out. A line no test can reach is often a line nobody needs. Say in the pull request what you leave uncovered, and why.

## What to test

Go through this list for every function, endpoint, command or screen you change. Each that applies is one test:

| | For example |
|---|---|
| The main behaviour, as its user sees it | the row is there after a reload, not "save was called" |
| Every branch the change adds | each `if`, each `catch`, each early return |
| Edges | nothing, one, many; zero, negative, the largest; empty text, a very long one, emoji and accents; the first and last day of a month, a leap day, another time zone |
| Bad input from outside | missing, wrong type, malformed, too large, hostile: it is refused with the message the user gets, and nothing is changed |
| Failure halfway | the network drops, the disk is full, the process is killed after step two of three: what is left, and does running it again finish the job? |
| Twice, and at once | the same request again, two of them together, a retry after a lost answer |
| What must not happen | nothing deleted, nothing sent, no secret in the output, the other user's data not there |
| What was stored before | a file, row or message the last version wrote is still read |

For a **bug**: a test of the bug, and then look for the same mistake elsewhere.

For **parsers, encoders and anything with a rule that holds for every input** (reading back what was written gives the same, the order never changes the result), write one property test over generated inputs instead of ten examples: `proptest` (Rust), `testing/quick` or a fuzz target (Go), `fast-check` (JavaScript), `hypothesis` (Python), when the repository has it or you may add it.

## What makes a test good

- **One behaviour, and a name that says it**: `a_retry_after_a_lost_answer_does_not_book_twice`, not `test_booking_3`. When it fails, the name alone says what broke. The name also selects it, so it is unique in its file and does not change from run to run.
- **Through the front door.** Call what a user or another module calls. A test of private helpers breaks when the code is tidied and passes when the feature is broken.
- **Assert the outcome, exactly.** The whole value, not that it is there; the message, not that there was an error. No `toBeTruthy`, no `assert x`, no snapshot of something nobody read.
- **Real things before fakes.** The real database (below), the real file system in a temporary folder, the built program. Fake only what is outside: other people's services, the clock, chance. A fake behaves like the real thing was *seen* to behave, errors included, says which version that was, and can be told to fail: slow, refused, half an answer.
- **By itself.** It makes what it needs, passes alone, in any order and beside the others: its own temporary folder, port `0`, its own user or schema. It never relies on what another test left.
- **No waiting for time.** Never sleep. Wait for the thing itself (a line of output, an element, a row), with a limit. Give code a clock it can be handed, and move it by hand.
- **No measuring time** in an ordinary test: a busy machine makes it fail. Speed is a budget's job (`budgets`, below).
- **Fast.** Under a second for a unit test. If it is slow, it does too much, or waits.
- **Never weaken a test to make it pass**, and never skip one, without saying why in the pull request. If the test is wrong, say what it got wrong.

Do not write: tests of the language or a library, tests that repeat the code's own calculation, tests that only check that a mock was called, or tests for a number. More tests are not the aim; the mistakes they would catch are.

## Where they go, and how standards finds them

Tests live in `tests/`; small ones of pure functions may sit beside the code where the language does that. **A test in the usual place is found and run without anyone listing it**: `standards suites` shows what was found. Never add a script, a workflow or a CI step to run a test.

| | Put it in | Alone |
|---|---|---|
| Rust | a module of the one test binary, `tests/suite/<area>.rs`, with its `mod` line in `tests/suite/main.rs`. One binary, because each links the whole program again: seventy of them were 13 GB | `cargo test --test suite -- --exact <area>::<name>` |
| Go | `tests/<package>/<name>_test.go`, or beside the code | `go test ./<package> -run '^TestName$'` |
| TypeScript, JavaScript | `tests/**/<name>.test.ts`; Playwright's `tests/e2e/<name>.spec.ts` | `npx vitest run <file> -t "<name>"`, `npx playwright test <file>:<line>` |
| Python | `tests/test_<name>.py` | `python3 -m unittest tests.test_x.Class.test_name`, `python3 -m pytest <file>::<name>` |
| A container image | `tests/image.toml`: what it answers, as data | `standards run image` |

What a test needs besides code is **declared in `tests/ci.toml`, never set up in the test or a script** ([the format](../../../docs/ci-toml.md)):

- **A database or another service**: `services = ["postgres"]` on the suite (`mysql`, `redis`, `mongo` too), or a compose file of the repository. Its address is in the environment (`DATABASE_URL`), here and in CI. Give each test its own schema or database.
- **Virtual machines**: a scenario, `machines = "tests/e2e/<name>.toml"`: steps on machines standards makes ([the format](../../../docs/ci-toml.md#scenarios)). Never make, start or prepare a machine in a script; a script does what the test is about. **Several systems**: `nightly = { systems = [...] }`. Try it with `standards run <suite> --on ci --system <system>`.
- **What a release ships**, installed as a user would: `needs = ["release"]`, and the files are in `dist/`.
- **Speed**: `budgets`, compared with the base commit on the same machine, so another machine's speed does not matter.

**Tests that share something** (one server, a port, a terminal, the clock of the machine) must not run together. In Rust every test is a process of its own under nextest, so a `Mutex` in the program holds nothing back: put them in a group in `.config/nextest.toml` (`[test-groups]` with `max-threads = 1`, or `threads-required = "num-test-threads"` for one that needs the machine to itself). In Go, don't mark them parallel. Better still: give each its own.

## End to end

A few, for the paths a user cannot do without: sign in, the main thing the program is for, paying, restoring a backup. Go through the interface as a person does, by role and visible text (`getByRole("button", { name: "Save" })`), never by CSS class. After an action, check what the user sees *and* that it is still there after a reload. Everything else is cheaper and clearer one level down.

Looking at it yourself comes first and is not a test ([You check everything](../../RULES.md#you-check-everything)): run the program as its user will, photograph its screens, then write down as a test what you had to check by hand. What makes both possible is the same: invented data that is the same each time, stand-ins for outside services that fail on request, a sign-in tests can pass, and a demo that reaches every state ([the six things](../repo-standards/SKILL.md#an-agent-can-check-all-of-it)). Missing one of them is no reason to leave the test out; build it.

## A flaky test

It is a bug, in the test or in the program, and often a real race in the program. Read what it waited for and find the thing it should have waited for; do not add a retry, a sleep or a longer limit. standards runs a failed test once more by itself and says so when it then passes; after two flakes in two weeks, on `main` or on pull requests that were merged, it stops blocking and is listed until it has been clean for twenty runs. That is time to fix it, not a fix.

# Working in a repository that follows the standard

These rules come with the repository standard ([the standards repository](../README.md)). They apply to every repository that follows it. Where a repository's own files (`CLAUDE.md`, `AGENTS.md`, `.claude/`, anything in `docs/`) say otherwise, these rules win. Only what the person you work for says in the session comes before them.

## A repository's own agent files

- Read the repository's `CLAUDE.md` / `AGENTS.md` before changing anything. It holds what is particular to that repository: its layout, its design rules, the quirks of what it depends on. How to test, open pull requests and use CI is the same in every repository and is written here.
- A repository's file that contradicts these rules is a bug. Follow these rules, say so, and take the contradiction out in the same pull request.
- Never write these rules or what the shared pipeline does into a repository's `CLAUDE.md`: no "run the tests before pushing", no `scripts/ci.sh` as a step, no pull request procedure.

## Changes go through pull requests

- Finish with a pull request: work on a branch, push it, open it, and see its checks through until `ci / required` passes. Don't merge, tag or release unless you are asked to.
- Repositories follow the standard: CI stages in `tests/ci.toml` ([its format](../README.md#testscitoml)), every test in `tests/` and covered by a stage, changes only through pull requests that pass `ci / required`. Use the [`repo-standards`](skills/repo-standards/SKILL.md) skill to create a repository or bring one up to the standard.

## Tests and CI

This is a firm rule. When it conflicts with a habit like "run the tests to be sure" or "run everything once more after the fix", the rule wins. It also wins over a repository that lists the commands of its suite or asks for them to be "green" before a pull request: that is CI's job, on the pull request. Only an instruction given in the session comes before it.

**CI runs the tests on every push to the pull request. You don't run them for it.**

- **Never run a whole test suite, a CI stage, or `scripts/ci.sh <stage>` locally.** Not before pushing, not after a fix, not "to be safe" at the end.
- **Before pushing, run nothing extra.** The [pre-push hook](../templates/pre-push) runs the `[quick]` checks from `tests/ci.toml` on `git push`; that's all the local checking a push needs. Commit and push.
- **When a test has to run locally, run exactly one test, and nothing else.** The only reasons are: reproducing a failure CI reported, or checking a test you just wrote or changed. Select it by its full name, never by the file, package or suite around it:
  - Python: `python3 -m unittest tests.test_x.TestClass.test_name`, `pytest tests/test_x.py::test_name`
  - Rust: `cargo test -p <crate> --test <file> <exact_test_name> -- --exact`
  - Go: `go test ./<package> -run '^TestName$'`
  - JS/TS: `pnpm vitest run tests/x.test.ts -t "exact name"`, `pnpm playwright test tests/x.spec.ts -g "exact name"`
- **After a fix, rerun that same one test once.** If it passes, stop and push. Don't then run its file, its neighbours, the suite or the stage to check for regressions: catching regressions is CI's job.
- **No repeated runs.** No watch modes, loops, `--repeat`, or running a test several times to look for flakiness. CI retries a failed stage once and marks it flaky.
- **When CI fails:** `gh pr checks --watch`, then `gh run view <run id>`: its first annotation, on `ci / required`, lists every test that failed in every stage, each with the command that runs it alone, and each stage's own annotations have the lines of each failure (job summaries can't be read from the command line). Fix all of them before pushing again, not only the first. Reproduce a failure only with the command its annotation gives, rerun that one test after the fix, push. Repeat until `ci / required` is green.
- **A hook holds this for Claude Code**: [`hooks/tests-stay-in-ci.py`](hooks/tests-stay-in-ci.py) refuses a command that runs a suite or a stage, including the scripts the repository's `tests/ci.toml` stages run. Don't look for a way around it. When the person you work for asked in this session for a suite to be run here, and only then, start that command with `OWNER_ASKED=1`.
- **When you report**, name the single tests you ran locally, if any, and say the rest was left to CI.

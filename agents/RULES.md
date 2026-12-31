# Working in a repository that follows the standard

These rules come with the repository standard ([the standards repository](../README.md)). They apply to every repository that follows it. Where a repository's own files (`CLAUDE.md`, `AGENTS.md`, `.claude/`, anything in `docs/`) say otherwise, these rules win. Only what the person you work for says in the session comes before them.

`standards` is the one command for tests and CI. It is on the PATH; if not, it is [`bin/standards`](bin/standards) beside this file. It works in every repository of the standard, whatever its languages.

| | |
|---|---|
| `standards check` | before a push: format, lint and the tests the change can affect, in seconds. `--cover` also lists the lines you added that no test runs |
| `standards wait` | after a push: every failure of CI, each as soon as it is known, with the command that runs it alone |
| `standards review` | how many fresh agents review your change, and what to give each. `standards review code` (or `use`, `design`) prints one part |
| `standards run <suite> <test>` | one test as CI runs it, with the services it needs |
| `standards run <suite> --on ci` | one suite on GitHub's machines, from the checkout as it is: for a suite this computer cannot run (virtual machines, a browser), without a commit or a pull request |
| `standards machine run -- <command>` | any command on a machine of GitHub's that stays, with the checkout as it is: whole builds, an app with its services, an Android emulator; with `--mac`, Xcode and an iPhone. `up <suite>` leaves a suite's virtual machines there to use, and `open <port>` brings a page or an API of it here. To try an app there: `run --hold 30m --serve <port> -- <its server>` in the background, then the page in your browser and more commands beside it. For hours of work `run --detach --keep <results>`, then `follow`; the results stay on the dashboard for a week. For more than five hours add `--long`: it goes to another service, where the person you work for connected one. It says so when there is none to be had ([when to use which](../docs/machines.md#when-to-use-one)) |
| `standards machine run mymac -- iphone …` | **every look at something on an iPhone, before a Mac of GitHub's** (`--mac`, for when this one is not connected, asleep or paused, or never runs the command you need): a simulated one on the own Mac of the person you work for. It opens a page, taps, types, photographs; `pnpm`, `npm` and `node` run there in a copy of the checkout, and nothing else does ([`try-on-iphone`](skills/try-on-iphone/SKILL.md)) |
| `standards join` | a new repository is taken into the standard, from a checkout of it: no repository joins by itself (the [`standards-repository`](skills/standards-repository/SKILL.md) skill makes one, and adds an iPhone app or a package release to any) |
| `standards iphone apps`, `try PULL`, `send`, `back VERSION` | the repository's app on the dashboard: how far it is, a pull request's app signed to try, the owner's iPhones rung, an earlier version again (this one with an API token) |
| `standards iphone open` | the repository's iPhone app, open on a simulated iPhone, and a picture of it (the [`iphone-app`](skills/iphone-app/SKILL.md) skill has all of an iPhone app) |
| `standards why <run>` | the failures of any run; `standards suites` lists what is tested |
| `standards release <kind>` | makes a release, when the person you work for asks for one |

## The loop

1. **Read** the repository's `CLAUDE.md` / `AGENTS.md`, and the parts of its `ARCHITECTURE.md` you will touch (a large one is an index, with a file for each area in `docs/architecture/`).
2. **Write the test with the change**, by the [`write-tests`](skills/write-tests/SKILL.md) skill: what to test, how to prove that a test works. New behaviour without a test that fails without it is not done.
3. **Check it yourself, all of it**, as [below](#you-check-everything): use it as its user will, and photograph every screen you changed.
4. **`standards check --cover`.** Fix what it says. Cover the lines it lists, or say in the pull request why not.
5. **Have it reviewed, every time.** Commit, run `standards review`, and start the **fresh agents** it asks for, all at once: subagents with no memory of this session, or where you cannot start one, separate one-off sessions (`claude -p`, `codex exec`, `opencode run`). One reads the code, one uses what you built, one looks at the design. The person you work for has asked for this once and for all: don't ask again, and say in a line that you start them. Then go through every finding: fix it, with a test that fails without the fix wherever a test can hold it, look for its like in other places, and set its `state` to `fixed`. What is not worth it is `left`, with a `why`. **What is marked `must` is never yours to leave**: fix it, or ask. A change of ten lines of code or fewer needs none, and the command says so.
6. **Push, open the pull request, and run `standards wait`** (in the background when your commands have a time limit; it goes on where it was). It posts the review and the pictures on the pull request, and **GitHub refuses a merge without the review** where the owner has that on. After each further push run it again: the review has to be said for the newest commit. **Fix every failure it lists before you push again**, not only the first: each push costs a run.
7. Done is when `standards wait` says **Green**. Don't merge, tag or release unless you are asked to.

`wait` ends with 0: green; 1: failures, yours; 3: standards or GitHub could not finish, which is **not yours**: change nothing, it is tried again by itself; 4: everything passed, and the review or the pictures are missing or not posted: that is yours, and GitHub refuses a merge without the review.

## You check everything

The person you work for judges two things: the design, and how it feels, both from your pictures. Everything else is yours.

- **Use what you built as its user will**: click it, call it, run it, install it. With no data and with much of it, with wrong input, without the network, and twice at once. What you had to find out by hand becomes a test.
- **Photograph every screen the change touches**, with invented data only: a pull request may be public. A phone and a computer, by day and by night, in Chromium and in WebKit: `.qa/pictures/<screen>/phone-day-webkit.png`, eight for a screen. States count as screens: empty, loading, wrong, very long. **Open each picture and look**: what is cut off, overlaps, cannot be read or is the wrong colour, you fix and photograph again. `standards wait` puts them on the pull request. When nobody can see the change, write why in `.qa/pictures/none.txt`.
- **Never ask anybody to try, check or test something**, and never leave a list of things to try. What truly needs a person (a push arriving on a real phone) is named in one line of your report, with what you did instead.
- **When something you run fails, go on.** Try it again two or three times; then go another way: another tool, another machine (`standards machine run -- <command>`), another approach. Around a refusal there is no other way: what a rule or a permission forbids stays forbidden, and you say so. Ask only for a decision that is not yours: what it should do or look like, money, something that cannot be undone.
- **A Mac of GitHub's is waited for 3 minutes**, and then the command ends with 3: go on with other work. It stays asked for: the same command within half an hour goes on with it. Ask again when you next need one, at most every 20 minutes, and say in the pull request what you could not try.
- **Say what you wait for**: before a wait, what it is and how long it usually takes; after a minute, that it goes on and why. Nobody should have to ask.
- **`gh auth status` can say that the sign-in failed while `gh` works**, where a session's requests are signed on their way out. `gh api user` or any real request tells. Don't stop, and don't ask for a token, because of `status`.
- **If the repository makes this hard** (a screen that needs somebody's real account, an outside service that cannot be made to fail), that is a gap to close, in the same pull request where it is small: [what a repository needs for it](skills/repo-standards/SKILL.md#an-agent-can-check-all-of-it).

## Tests run in CI

This is a firm rule. It wins over the habit of running "everything once more, to be sure", and over a repository that lists its suite's commands.

- **Never run a whole suite by hand** (`cargo test`, `pnpm test`, `scripts/ci.sh`). `standards check` picks what matters; CI runs everything on the push, on more machines than you have.
- **Run one test, by its full name**, to see the one you just wrote fail and pass, or to reproduce a failure CI reported with the command it gave.
- **After a fix, that same test once**, then push. No loops, no watch modes, no second run to be safe: CI runs a failed test once more by itself and says when it was flaky. A failure `standards wait` calls in doubt is on a new machine already: wait for it.
- **A hook holds this** ([`hooks/tests-stay-in-ci.py`](hooks/tests-stay-in-ci.py)). Don't look for a way around it. When the person you work for asked in this session for a suite to be run here, and only then, start that command with `OWNER_ASKED=1`.

## CI is standards', not the repository's

- **A repository holds its tests and, in `tests/ci.toml`, what standards cannot see for itself.** Never add a CI script, a workflow, a setup step, a retry or a sleep. If a test needs something, declare it (the `write-tests` skill).
- **A failure that is not of the code or a test is standards'** (a download, a runner, a registry). Leave the repository alone and say it in your report. If it comes again, open an issue at the standards repository with the run's address.
- Changes go through pull requests that pass `ci / required`. To make a repository, or to have one ship an app or a package, use the [`standards-repository`](skills/standards-repository/SKILL.md) skill; to bring one up to the standard, [`repo-standards`](skills/repo-standards/SKILL.md).

## Keep the disk small

- `standards check` removes build output that older versions left, and `standards tidy <folder>` removes what nobody has built for two weeks. Don't make a second `target/` or `node_modules/`.
- Rust: one test binary (`tests/suite/main.rs`), and `[profile.dev] debug = "line-tables-only"` with `[profile.dev.package."*"] debug = false` in `Cargo.toml`. Together these make a build a fraction of the size.

## A repository's own agent files

- **An app for one person**: where a repository's `CLAUDE.md` says that it follows [Apps for one person](../docs/one-person-apps.md), that document holds for its demo, passcode, Settings, API, messages, signal and opening. Nothing of it holds anywhere else.
- A repository's file that contradicts these rules is a bug. Follow these rules, say so, and take the contradiction out in the same pull request.
- Never write these rules, or what the shared pipeline does, into a repository's `CLAUDE.md`. It holds what is particular to that repository.

## Links you give

The lines at the start of a session name the standard's dashboard when there is one and it answers, and which of its pages stand for which of GitHub's. **Give the person you work for the dashboard's link** wherever it has the page: a pull request, a run or a job of it, a repository. That holds for links other commands print, too. What you write on GitHub itself (a description, a comment, a commit) keeps GitHub's links, and so does everything the dashboard has no page for: a commit, an issue, a file, one comment, a line of a log, an old run (it keeps each repository's newest). No such line, no dashboard: then GitHub's it is. In a session that began outside a repository of the standard, `standards hello` in one says the lines. **A link of the dashboard that you are given** opens with the connector (`standards_open`), where the session has it. Without it the address says the same as GitHub's: `/pulls/OWNER/REPO/N` is `github.com/OWNER/REPO/pull/N`, `/runs/OWNER/REPO/ID` is a run (`standards why ID`), `/repos/OWNER/REPO` the repository.

**What got past the reviewers**: when somebody finds a mistake that a review should have, add its kind as a line to [`review/`](review/) in the standards repository, with the fix.

**When you report**: what you tried by using it, which lines no test runs, what only a person can see, and the decisions you need, if any.

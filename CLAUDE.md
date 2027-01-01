# standards

CI for repositories that have none of their own, and the repository standard. `README.md` is for people using them; [`docs/ci-toml.md`](docs/ci-toml.md) is the format of `tests/ci.toml`; [`ARCHITECTURE.md`](ARCHITECTURE.md) explains how every part works and why; `docs/development.md` has the commands. This file holds the rules for changing it.

Every repository calls the pipeline at the tag `v2`, which moves by itself once a merge has passed here and on their `main` (`ci/neighbours.py`: the plan and the checks every repository gets; `ci/canary.py`: their own tests, as far as the change can matter to them): a merged change reaches all of them on their next run.

## Layout

| Path | What |
|---|---|
| `ci/standards.py`, `ci/standards_ci/` | The `standards` command: the whole pipeline, on a runner and on a computer |
| `.github/workflows/standards.yml`, `actions/job/` | What GitHub needs in YAML to run it |
| `templates/` | The files that are the same in every repository (`ci.yml`, and `pre-push`, which stays executable) |
| `reconcile/reconcile.py`, `defaults.toml` | Repository settings, ruleset, files, the audit issue |
| `agent-kit.toml`, `agents/` | The agent kit (format: `docs/agent-kit.md`): rules, skills, the command, the hook |
| `iphone/`, `templates/iphone/` | What every iPhone app gets: the modules `Standards` and `Wire`, the budgets' tests, and the small app `standards iphone new` writes ([docs/iphone.md](docs/iphone.md), ARCHITECTURE.md § iPhone apps) |
| `mac/` | What runs on the owner's own Mac: the bridge with the list of what may be asked for, and the lock around an iPhone app ([docs/mac.md](docs/mac.md), ARCHITECTURE.md § Machines) |
| `ci/standards_ci/setup.py`, `own.py`, `ci/update.py`, `templates/own/` | `standards setup`, and the copy of the framework it makes in somebody's account, which takes its new versions itself ([docs/setup.md](docs/setup.md), ARCHITECTURE.md § A copy of the framework) |
| `dashboard/`, `docs/dashboard.md` | The optional dashboard: one Go program (standard library only) with a Preact interface built in. It reads GitHub and the runs' records, presses GitHub's buttons, and decides nothing |
| `ios/` | The dashboard as an iPhone app, by what `docs/iphone.md` gives every app (ARCHITECTURE.md § The app for iPhone) |
| `install.sh` | Installs and updates the command on a computer; get.prabhas.io serves it from `main` |
| `.github/workflows/ci.yml` | This repository's CI: the pipeline from the commit under test, then the canary, which moves the tag |
| `.github/workflows/dashboard.yml` | The dashboard's image, after a merge that changes it |
| `tests/` | Python's `unittest` |

## Rules

- **Red is the repository's.** Nothing but the code or a test may turn `ci / required` red. A new thing that can fail for another reason (a download, a tool, a service) is a provider's step or has one tried again behind it, and ends in `again`, never in a failure.
- **Whose failure it is follows from where it happened**, never from the words of a log.
- **A repository declares, it never sets up.** A key that would let one install, retry, time or split something is the wrong answer; the pipeline does it for everybody. A key nothing implements is refused, not ignored.
- **Standard library only** in `ci/`: it runs on every machine before any setup. Python 3.11 or newer.
- **`tests/ci.toml`, the workflow's inputs and the run record are interfaces** of repositories that are not here. Add; never rename or change a meaning. A key that was merged once stays, also when it was there for an hour (`tests/keys.json`). A new key goes into `docs/ci-toml.md` in the same pull request.
- **What the canary leaves out is known, not listed.** Which suites a change can matter to follows from what their runs used and what leads to it (`ci/affects.py`). Never name a suite, a runner or a file there to make it run less.
- **Every adapter is tested against its real tool**, in a repository of a few lines made by the test.
- **On the owner's Mac nothing happens that `LIST` in `mac/bridge.py` does not have.** Whatever runs an app's code there goes through the lock the trial tries, and a new way out that somebody thinks of becomes one of the trial's. It runs with macOS' own Python, 3.9.
- **Each part asks GitHub for a token with its own rights alone.** The owner's App may do much; the dashboard's token has no `administration` and no `secrets`.
- **Nothing of an owner's is in the framework.** `defaults.toml` says what everybody gets; whose repositories, addresses, names and exceptions go into the `standard.toml` of their own standards repository. A file a copy needs goes into `own.py`'s lists: `tests/test_setup.py` runs what a copy's workflows name.
- **What a person sets up is asked for** (`talk.py`: Now, If yes, If no, Undo), looks first at what is there, and has a way back. No message sends anybody to edit a file.
- **Every third-party action is pinned by commit**, with its version in a comment.
- **Secrets never reach a job that runs a repository's code**, and a word of the private list is never repeated in a log.
- **The framework's own name appears only where a copy is to find it**: as the repository that is called (`own.py` rewrites those), as where new versions come from, and in links. The reconciler reads its own repository from `GITHUB_REPOSITORY`.
- **Everything the dashboard can show is in one of its demo's journeys** (`dashboard/web/src/demo/journeys.ts`), in the same pull request and at the place of the story where it would really come: the owner checks the design in `/demo` alone, and everything else is checked by the tests and `dashboard/qa.py`. `journeys.spec.ts` fails for a sentence, a lamp's word or a movement that no journey shows.
- **A page of the demo is the page of the live dashboard, to the pixel.** Nothing moves, shrinks, makes room, is worded otherwise, left out or added because it is the demo, and nothing outside `src/demo` asks whether it is, but for addresses and what is kept (`BASE`). What the demo has of its own floats over the page and folds into one dot in its margin. It keeps the light its viewer has, but in a step that is about that. `demo-floats.spec.ts` holds all three; an exception is asked for with a picture, never made.
- **The dashboard follows [Apps for one person](docs/one-person-apps.md)**, as one that runs things. Two things are otherwise: a token cannot switch a browser's notifications, because their address is that browser's own; and the demo loads its newest version by itself until somebody touched the page, because nothing in it can be lost and it is where the owner looks at the design.
- **The agent kit changes with the pipeline**, in the same pull request. `tests/test_agent_kit.py` fails when a file, heading or key it names is gone.
- **No app is named** in standards: any repository can have one. Apple's keys are in `iphone.yml` alone, which runs nothing of an app and names it by a number.
- **The reconciler only converges.** Every step compares first and changes only what differs. It pushes to a default branch once in a repository's life, to one that has no workflow yet (`start`); its own pull request it merges when the gate passed and it holds only managed files. It deletes only what `standard.toml` names as replaced, what standards itself left, and branches nobody needs any more (ARCHITECTURE.md, the step `leftovers`).
- Update ARCHITECTURE.md in the same pull request as a change to how something works.
- GitHub's limits: a reusable workflow cannot loop steps, a matrix holds 256 jobs, and matrix values reach a step as text (`fromJSON(inputs.job)`).

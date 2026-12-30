# Your own standards

`standards setup` puts standards into your GitHub account, from a terminal. This page says what it makes, what you can change and how all of it goes away again.

```bash
curl -fsSL https://get.prabhas.io/standards/install.sh | sh
standards setup
```

## What it asks, and makes

| | It makes | Taken back by |
|---|---|---|
| **1. Your GitHub App** | An App that belongs to you and stands for you everywhere: here, in CI, in the dashboard. Your browser opens GitHub with everything filled in; you press *Create*, then *Install*. Its key lies on this computer, readable by you alone, and in one secret of your standards repository | `standards remove`, or delete it at GitHub |
| **2. Your standards repository** | `my-standards`, or the name you type. A copy of the framework and your settings. It is public, because GitHub lets a public repository use only public ones; nothing secret is in it. A private repository stands there by its number, and by its name only where you choose something else of its own for it | `standards remove` |
| **3. Your repositories** | You say which: all, all but some, or only some. In each one you choose, `.github/workflows/ci.yml`: by a pull request that merges by itself once its checks passed, or at once where there was no CI yet. From then on a change reaches `main` only when `ci / required` is green | `standards remove <repository>` |

Whatever is there already is left as it is. When something breaks in the middle, the same command goes on from there and makes nothing twice. The end of each run lists what it changed.

On a second computer you need nothing of this to work: the command finds your settings by what a repository calls.

## A command each, whenever you like

| | |
|---|---|
| `standards` | How everything stands, and what to do where something is not right |
| `standards setup dashboard` | Asks for its address and writes `compose.yml` and `.env` for your server. It waits until the dashboard answers and says what is wrong on the way: no DNS, no certificate, nothing behind it. Then a link lets you choose your passcode. Where a dashboard is already, it asks there whether it may give it your App |
| `standards setup iphone` | Apple's key and the day your membership renews, for [apps without the App Store](iphone.md) |
| `standards setup agents` | [What your coding agents are told](../README.md#for-coding-agents), on this computer |
| `standards setup <repository>` | One repository more |
| `standards settings` | The settings, with questions |
| `standards undo <number>` | Takes one change back. Each says its number when it is made |
| `standards update [<version>]` | The newest release of the command, and the newest version of the framework in your repository. With a number, that release of the command alone |
| `standards remove [<repository>]` | One repository out, or everything: every workflow file and branch rule, your standards repository, the App's place in your account. The code and the tests of your repositories are never touched |

## The settings

They are in `standard.toml` of your standards repository. `standards settings` changes it with questions, the dashboard with switches (*Settings → Your repositories*), and you may edit it. What it does not say is as [`defaults.toml`](../defaults.toml) beside it has it: every key, with what it does.

```toml
owner = "alex"
repositories = "all"               # each new one as well; or the names of some
leave_out = ["notes", "id:1234"]   # not these; a private one by its number, since everybody can read this file

[updates]
when = "by itself"                 # or "when I say so"

[people]
may_write = ["sam"]                # who else may open, close and merge pull requests

[branches]
keep = ["gh-pages", "live/*"]      # these stay; others go once nobody needs them

[dashboard]
address = "https://ci.example.com"

[repos.vault]
skip = ["nightly"]                 # what is left out in one repository
```

`skip` can name `nightly`, `settings`, `security`, `ruleset`, `files`, `secrets`, `leftovers` (branches nobody needs) and `audit`.

## New versions

Your repositories call your copy, at its tag `v2`. When a new version of the framework is out, your repository takes it by itself. It plans every repository of yours with it, then runs their own tests with it on branches that go away again. Only when nothing turned red that was green before does the tag move. What would break something is held back and said in an issue of your standards repository, and the next version is tried anew.

With a dashboard this begins as soon as there is a version. Without one GitHub looks every hour, when it finds the time.

## What is where

| Where | What |
|---|---|
| Your standards repository, secrets | `STANDARDS_APP_ID` and `STANDARDS_APP_KEY`: what the reconciler and the updates speak with |
| This computer, `~/.config/standards` | Which App and repository are yours, the App's key (`app.pem`), the list of changes |
| This computer, `~/.local/share/standards` | The command |
| Your dashboard's data | The App's key again, and [what else it keeps](dashboard.md#what-it-needs) |

The App may do much: it changes branch rules and secrets, because the reconciler has to. Each part asks GitHub for a token that may do only what that part needs, for an hour at most.

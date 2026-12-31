---
name: standards-repository
description: Make a new repository that standards looks after, or have any repository of the standard ship something - an iPhone app or a package release. Use when somebody says "make a repository called X with standards", "add X to standards", "give X an iPhone app", "have X release a binary, a deb, a crate or an image". Two parts, each works without the other.
---

# A repository with standards, and what it ships

**Part 1** makes the repository. **Part 2** has one ship something: an iPhone app, or a package. Do only the part that was asked for. Part 2 is for any repository, new or years old, and can be done twice: once for an app, once for a package.

What neither part ever adds: a workflow, a CI script, a release script, a signing setting. standards brings those itself.

## Part 1: a new repository

1. **Ask only for what was left out**: the name, public or private, and one sentence on what it is. A private repository on GitHub's Free plan gets no rulesets: say so once where it matters.
2. **Make it**, with nothing in it:

   ```
   gh repo create <owner>/<name> --private --description "<one sentence>"     # or --public
   ```

   Where this session may not make one, give the person this link with everything filled in, and wait for them: `https://github.com/new?name=<name>&description=<text>&visibility=private`.
3. **Have standards take it in**, from a checkout of it:

   ```
   git clone https://github.com/<owner>/<name> && cd <name>
   standards join
   ```

   It asks the dashboard, which writes the repository's name into the list of the owner's own standards repository. A repository never joins by itself. Without a shell: `join` with the repository's link, by `standards_do_lasting` of the connector.
   - It says that **the App may not see it**: give the person the page it names, where they let the App in, and run it again.
   - Within a few minutes the default branch has the workflow, the hook and a LICENSE, and from then on it takes nothing but pull requests. `git pull --rebase` before the first push.
4. **The first pull request** has what only this repository can say, by the [`repo-standards`](../repo-standards/SKILL.md) skill: README, CLAUDE.md, ARCHITECTURE.md, `docs/development.md`, the first code and a first real test of it. If something is to run on a server: a Dockerfile, a health address and a `compose.yml`.
5. **Stay until `standards wait` says Green.** Merge it if the person asked for the whole repository, and give them its page on the dashboard. It ships nothing yet: say that part 2 is there.

## Part 2: what it ships

First look at what is there: `[release]` and `[iphone]` in `tests/ci.toml`, and `standards suites`. A repository that is not in standards yet gets step 3 of part 1 first; ask before you do that.

**Ask only what cannot be changed later or guessed**, all of it in one question.

| | An iPhone app | A package |
|---|---|---|
| Ask | The name under its icon. Its `id`, which can **never** change. The icon's colour. Whether it has widgets, a share sheet or notifications | What is shipped: programs, `deb` or `rpm`, crates, container images, an install script. Released when somebody asks, or at each merge |
| Add | `standards iphone new --name … --id … --colour … --with …`: a small app that works, in `ios/`, and `[iphone]` | `[release]` in `tests/ci.toml`, by [its keys](../../../docs/ci-toml.md#release), and an `install.sh` from [the template](../repo-standards/templates/install.sh) where people install a program |
| Try before the merge | `standards iphone open --on mymac --picture .qa/pictures/first.png`, or the pictures CI puts on the pull request | `standards release rehearse`: everything that is released is made here, and nothing is published |
| First version | By itself, a while after the merge. `standards iphone apps` says how far it is. It is signed once the owner has Apple's membership; until then it waits, and that is no failure | `standards release minor`, after the person's yes. Then install it from where it really lies, on a clean machine (`standards machine run -- …`), and use it |
| From then on | The [`iphone-app`](../iphone-app/SKILL.md) skill: building, trying, pictures | A release is one press on the dashboard, or `standards release` |

**One pull request for it**, until it is green. Leave out what the app or the program itself is to become: that is its own work, and its design is asked for first.

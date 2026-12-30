# OWNER/NAME

Every repository of yours calls the CI in here. It is a copy of [standards](https://github.com/prabhask5/standards), and it keeps itself up to date: a new version comes in by itself, is tried on your repositories, and only when it breaks nothing do they all use it.

- **[`standard.toml`](https://github.com/OWNER/NAME/blob/main/standard.toml) is yours.** `standards settings` changes it with questions, your dashboard with switches, and you may edit it here.
- **Everything else is the framework's** and is written over by its next version.
- **Nothing secret is in here.** The key of your GitHub App is one of this repository's secrets, which nobody can read back.

`standards` in a terminal says how everything stands. [What a repository can declare](../../docs/ci-toml.md), [the dashboard](../../docs/dashboard.md), [iPhone apps](../../docs/iphone.md), [your Mac](../../docs/mac.md), [how it works](../../ARCHITECTURE.md).

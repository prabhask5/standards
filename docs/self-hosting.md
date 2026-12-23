# Your own machines

By default every job runs on GitHub's runners, which are free for public repositories. When you want more cores, or virtual machines that start faster, some or all jobs can run on a server of yours. Everything else stays the same: runs are started by GitHub Actions, and results are checks and a comment on the pull request.

## Turn it on

In `standard.toml` of your copy of standards:

```toml
[ci.backends]
default = "github"                                           # where a job goes when nothing says otherwise
self-hosted = { labels = ["self-hosted", "standards"], jobs = 6 }
prefer = { machines = "self-hosted" }                        # suites that make virtual machines go to the server
```

`prefer` takes `machines`, `services`, `devices` and `any`. `default = "self-hosted"` sends everything there. Nothing of this is in a repository.

## The runners

Register GitHub's [self-hosted runners](https://docs.github.com/en/actions/hosting-your-own-runners) with the labels above. On a personal account a runner belongs to one repository, so each repository needs its own; an organization can share them.

- **One job, one fresh machine.** Run each runner in a virtual machine that is made for the job and deleted after it (`config.sh --ephemeral`). standards assumes a clean machine, as GitHub's are: it does not put a dirty one back.
- **What must be on it**: Ubuntu 24.04, `git`, `python3` (3.11 or newer), `curl`, `jq`, `sudo` without a password, Docker with Compose and Buildx, `rustup`, Node. `/dev/kvm` for suites with `machines`.
- **How many**: as many as `jobs` says. A job waits while all of them are busy.

## What never goes there

- **A pull request from a fork** always runs on GitHub's runners, whatever the settings say. Nobody else's code reaches your server.
- **Suites that need a Mac** run on GitHub's Macs.

If the server is down, set `default` and `prefer` back to `"github"`: the next run is on GitHub's.

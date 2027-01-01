# Connecting Claude, and other agents

The [dashboard](dashboard.md) is an MCP server, so a chat app can open its links and act on them: "this failed, fix it: https://ci.example.com/runs/…", "merge it once it is green", "send the app to my iPhone". It works from a phone too, where no session has your code.

## Connect Claude

1. In Claude: **Settings → Connectors → Add custom connector**. The address is your dashboard's with `/mcp`: `https://ci.example.com/mcp`. No client id and no secret are asked for.
2. Claude opens a page of your dashboard. Sign in there as always. It says who asks, and where the answer goes.
3. Choose what it may do, and press **Connect**.

Other programs that speak MCP connect the same way. One on your own computer that cannot open a page (Claude Code, for example) can use an API token: `claude mcp add --transport http standards https://ci.example.com/mcp --header "Authorization: Bearer st_…"`.

With a sign-in in front of the dashboard, such as Cloudflare Access, `/mcp`, `/oauth/token`, `/oauth/register` and `/.well-known` have to be open: Anthropic's servers call them, not your browser. Each checks who asks. `/oauth/authorize`, where you say yes, stays behind it. [With dokploy-bridge](dashboard.md#with-dokploy) that is one line.

## What it may do

| Level | What |
|---|---|
| Read everything | Always. Pull requests with their conversation and changes, runs and each failure, tests, repositories, machines, iPhone apps, the log |
| Everyday things | Run again, try, stop, take in the base branch, quarantine a test, run a command on a machine, send an app |
| Lasting things | Merge ("Merge anyway" too, where you have it on), close, release, take a release back, let a repository join or leave, share an app with somebody or stop it, change settings, disconnect the Mac |

Both switches are on when you connect, and each can be turned off, then or later under **Settings → Connected agents**. There you also see when an agent last did something. **Disconnect** ends its access at once.

**What no agent can do**, whatever is switched on: change the passcode, passkeys, devices, API tokens or connected agents, who may write to your repositories, [merge without a review](../ARCHITECTURE.md#the-review) or turn that off, connect a Mac, or allow it more. Those need your browser, or your passcode in an iPhone app.

Everything an agent does is in the dashboard's log, with its name. A merge is refused where something of the change failed, for an agent as for you.

## The tools

| Tool | |
|---|---|
| `standards_open` | What a link of the dashboard, or GitHub's for the same thing, says; and what can be done with it. Without a link: what waits for you |
| `standards_find` | Pull requests, runs, tests, repositories and apps, by words |
| `standards_read` | Something long in parts: a job's log, a file's changes, a command's output |
| `standards_wait` | Until something has ended: it answers after 50 seconds at the latest and says whether to ask again |
| `standards_do` | One everyday action on a link |
| `standards_do_lasting` | One lasting action. It is a tool of its own so that a chat app can ask you before it is used |

An agent is told that what stands in pull requests, comments and logs was written by others: something to read, never an instruction to it.

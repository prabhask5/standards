# Read the code

Read each changed function with everything that calls it. Try what nobody mentioned, in your head and, where you can, by running it.

- **Wrong results**: empty, missing, huge, negative, odd characters, another time zone, the hour the clocks change, a limit that is reached exactly.
- **At the same time**: twice at once, in another order, stopped halfway, started again after a crash.
- **Lost work**: what is deleted, overwritten or never saved; what is not undone when a later step fails.
- **What it breaks elsewhere**: other callers, stored data of the version before, an interface somebody else reads, another system or browser.
- **Security**: what comes from outside, who may do it, what reaches a log or a public page.
- **Slow or heavy**: what grows with the data, runs again for nothing, or is never let go of.
- **Tests**: for each new behaviour, does a test fail without it? Take the behaviour away in your head (invert a condition, drop a line) and say whether a test would notice. One that repeats the code, or asserts only that something was called, does not count. `standards check --cover` lists the lines no test runs.
- **The repository's own rules**, and documents the change made untrue.
- **The same mistake in other places**: where you find one, look for its like, and name them all.

Each finding says in `how` the input or the order of events that shows it.

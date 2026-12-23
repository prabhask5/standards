# <Project>: architecture

<Two or three sentences: what it does, for whom, and the one or two constraints that shaped every design decision (a quota, a latency budget, "never lose a byte", running on one small server, ...).>

## Contents

<One line per section below, linked.>

## The system at a glance

<A diagram (ASCII or Mermaid) of every running piece and how they talk: processes, containers, databases, queues, external APIs, browsers, CLIs. Under it, one short paragraph per piece: what it is, its language and framework, where it runs.>

**Tech stack:** <languages, frameworks, libraries that matter, datastores, hosting, with versions where they matter.>

## <One section per component or major subsystem>

For each, in this order, as far as it applies:

- **Responsibility**: what it owns and what it deliberately doesn't.
- **How it works**: the data structures, algorithms and protocols, at the level of real names (functions, modules, tables, endpoints). Show the non-obvious code paths with short excerpts.
- **Request / data lifecycle**: a step-by-step walk through the main flows (a request, a sync, a job run), with sequence diagrams for anything with more than two actors.
- **State and storage**: schemas, key formats, file layouts, migrations, consistency guarantees.
- **Concurrency and failure**: what runs in parallel, what is locked, what happens on timeout, crash, partial failure, restart; idempotency; retries.
- **Performance**: the hot paths, caches (with TTLs), batching, complexity, and measured numbers or budgets.
- **Security**: authentication, authorization, secrets handling, input validation, what an attacker could try and what stops them.
- **Trade-offs**: every significant decision as *chose X over Y because Z; the cost is W*.

Typical sections: frontend (rendering, state, routing, offline/PWA, accessibility, design system), backend/API (endpoints, auth, business rules), data layer, background jobs, integrations with outside services (and their quirks, with versions), CLI, browser extension, native pieces.

## Infrastructure and deployment

<How it is built (Dockerfile stages, build tooling), packaged (images, binaries, installers), configured (environment variables, config files, secrets), deployed (where, by what, on which trigger), and observed (health checks, logs, metrics, monitors). Include the network path a request takes in production (DNS → proxy → container).>

## Testing and CI

<The layers of tests and what each proves (unit, integration, end-to-end, property, golden, visual, performance), the fakes and fixtures, how flaky tests are handled, what tests/ci.toml adds to what standards finds, what runs only on main or at night and why, releases.>

## Limits and future work

<Known limitations, scaling ceilings and what would change first if they were hit.>

## Glossary

<Domain terms and project-specific names, one line each.>

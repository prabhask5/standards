# Security

Please report a vulnerability privately, through this repository's **Security** tab → **Report a vulnerability**. Don't open a public issue.

Things that count: a way for pull request code to reach secrets or a write token through the pipeline; a stage seeing secrets it didn't list; the reconciler changing something `standard.toml` doesn't ask for; a release artifact that could be swapped without the checksums or attestations noticing.

Reports are read by the maintainer, Prabhas Kurapati, who will reply within a week. Fixes go to `main` as soon as they're ready, which every repository using `@main` picks up on its next run. Reporters are credited unless they'd rather not be.

# Security

Please report a vulnerability privately, through this repository's **Security** tab → **Report a vulnerability**. Don't open a public issue.

Things that count: a way for pull request code to reach secrets or a write token through the pipeline; a stage seeing secrets it didn't list; the reconciler changing something `standard.toml` doesn't ask for; a release artifact that could be swapped without the checksums or attestations noticing.

Reports are read by the maintainer, Prabhas Kurapati, who will reply within a week. A fix is merged as soon as it's ready. The tag `v2` moves to it once nothing turned red with it, and every repository that calls the tag has it on its next run; a copy made by `standards setup` takes it by itself. Reporters are credited unless they'd rather not be.

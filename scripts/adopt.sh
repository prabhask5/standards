#!/usr/bin/env bash
# Make a fork or copy of this repository yours: point the pipeline, the stub and the standard at
# your repository and account, so your repositories use your copy.
#
#   scripts/adopt.sh <owner>/<repository> "<your name>"
#   e.g. scripts/adopt.sh octocat/standards "Mona Lisa Octocat"
#
# It edits the files in place (review with `git diff`, then commit). LICENSE and the git history
# keep the original author, as the MIT license asks.
set -euo pipefail
cd "$(dirname "$0")/.."

repo="${1:-}"
name="${2:-}"
if ! [[ "$repo" =~ ^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$ ]] || [ -z "$name" ]; then
  echo "usage: scripts/adopt.sh <owner>/<repository> \"<your name>\"" >&2
  exit 2
fi
owner="${repo%%/*}"
from_repo="prabhask5/standards"
from_owner="prabhask5"

files=(.github/workflows/pipeline.yml templates/ci.yml templates/pre-push standard.toml
       README.md CONTRIBUTING.md SECURITY.md docs/development.md)
for f in "${files[@]}"; do
  [ -f "$f" ] || continue
  # Repository first (it contains the owner), then the owner in the standard.
  sed -i.bak -e "s#${from_repo}#${repo}#g" "$f"
  rm -f "$f.bak"
done
python3 - "$owner" "$name" <<'PY'
import re, sys
owner, name = sys.argv[1], sys.argv[2]
p = "standard.toml"
s = open(p).read()
s = re.sub(r'^owner = ".*"$', f'owner = "{owner}"', s, count=1, flags=re.M)
s = re.sub(r'^license_holder = ".*"$', f'license_holder = "{name}"', s, count=1, flags=re.M)
s = s.replace("every repository of prabhask5", f"every repository of {owner}")
# Exceptions name the original owner's repositories; yours start empty (keep this repository's own).
s = re.sub(r'\n\[repos\.dotfiles\]\n(?:[^\[].*\n)*', "\n", s)
s = s.replace("If prabhask5/.github exists", f"If {owner}/.github exists")
open(p, "w").write(s)
PY
left=$(grep -rln "$from_owner" "${files[@]}" 2>/dev/null | grep -v README.md || true)
echo "Adopted for $repo ($name)."
[ -z "$left" ] || echo "Mentions of $from_owner remain in: $left (review them)"
cat <<NEXT

Next:
  1. git diff, then commit and push to $repo (public, so your other repositories can call it).
  2. In $repo: add the secrets STANDARDS_TOKEN (a fine-grained token over all your repositories,
     see README.md "Run your own") and NTFY_URL (optional NTFY_TOKEN).
  3. Run the Reconcile workflow once with dry_run, read what it would change, then let it run.
NEXT

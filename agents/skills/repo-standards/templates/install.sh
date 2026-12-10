#!/bin/sh
# Install <NAME> from its GitHub release, checking the download against the release's SHA256SUMS.
#   curl -fsSL https://raw.githubusercontent.com/<owner>/<REPO>/main/install.sh | sh
#   ... | sh -s -- --version 1.2.3 --prefix "$HOME/.local"
# Expects release files named <NAME>-<version>-<target>.tar.gz holding the binary at the top level.
set -eu

NAME="<NAME>"
REPO="<owner>/<REPO>"
version=""
prefix="/usr/local"

while [ $# -gt 0 ]; do
  case "$1" in
    --version) version="${2#v}"; shift 2 ;;
    --prefix) prefix="$2"; shift 2 ;;
    -h|--help) echo "usage: install.sh [--version X.Y.Z] [--prefix DIR]"; exit 0 ;;
    *) echo "install.sh: unknown option $1" >&2; exit 2 ;;
  esac
done

need() { command -v "$1" >/dev/null 2>&1 || { echo "install.sh: needs $1" >&2; exit 1; }; }
need curl; need tar; need uname

case "$(uname -s)" in
  Linux) os=unknown-linux-musl ;;
  Darwin) os=apple-darwin ;;
  *) echo "install.sh: unsupported system $(uname -s)" >&2; exit 1 ;;
esac
case "$(uname -m)" in
  x86_64|amd64) arch=x86_64 ;;
  aarch64|arm64) arch=aarch64 ;;
  *) echo "install.sh: unsupported CPU $(uname -m)" >&2; exit 1 ;;
esac
target="$arch-$os"

if [ -z "$version" ]; then
  # The newest release that is neither a draft nor a pre-release, among v* tags only.
  version=$(curl -fsSL "https://api.github.com/repos/$REPO/releases?per_page=30" \
    | grep -E '"(tag_name|prerelease|draft)"' | paste - - - \
    | grep '"prerelease": false' | grep '"draft": false' \
    | sed -n 's/.*"tag_name": "v\([^"]*\)".*/\1/p' | head -1)
  [ -n "$version" ] || { echo "install.sh: no release found" >&2; exit 1; }
fi

file="$NAME-$version-$target.tar.gz"
base="https://github.com/$REPO/releases/download/v$version"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

echo "Downloading $NAME $version ($target)"
curl -fsSL -o "$tmp/$file" "$base/$file"
curl -fsSL -o "$tmp/SHA256SUMS" "$base/SHA256SUMS"

want=$(awk -v f="$file" '$2 == f || $2 == "*"f { print $1 }' "$tmp/SHA256SUMS")
[ -n "$want" ] || { echo "install.sh: $file is not listed in SHA256SUMS; not installing" >&2; exit 1; }
if command -v sha256sum >/dev/null 2>&1; then have=$(sha256sum "$tmp/$file" | cut -d' ' -f1)
else have=$(shasum -a 256 "$tmp/$file" | cut -d' ' -f1); fi
[ "$want" = "$have" ] || { echo "install.sh: checksum mismatch for $file; not installing" >&2; exit 1; }

tar -xzf "$tmp/$file" -C "$tmp"
sudo=""
if [ ! -w "$prefix/bin" ] && [ "$(id -u)" != 0 ]; then need sudo; sudo=sudo; fi
$sudo mkdir -p "$prefix/bin"
$sudo install -m 0755 "$tmp/$NAME" "$prefix/bin/$NAME"
echo "Installed $prefix/bin/$NAME ($("$prefix/bin/$NAME" --version 2>/dev/null || echo "$version"))"

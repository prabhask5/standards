#!/bin/sh
# Installs the `standards` command on your computer (macOS or Linux), without root:
#   curl -fsSL https://get.prabhas.io/standards/install.sh | sh
# That is this file as it is in the repository. Run it again to update.
#   STANDARDS_VERSION      a release other than the newest (v2.1.0), or any tag or commit
#   STANDARDS_LIB_DIR      where it is kept (default ~/.local/share/standards)
#   STANDARDS_INSTALL_DIR  where the command is linked from (default ~/.local/bin)
#   STANDARDS_RELEASE      where it comes from (default: the releases of the repository on GitHub)
set -eu

say() { printf '%s\n' "$*"; }
die() { printf '%s\n' "$*" >&2; exit 1; }
ok() { if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then printf '\033[32m✓\033[0m %s\n' "$*"; else printf '✓ %s\n' "$*"; fi; }

# The Python there is, if it is new enough: `python3` first, then those a package manager adds beside it.
find_python() {
  for p in python3 python3.14 python3.13 python3.12 python3.11 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null && { command -v "$p"; return; }
  done
  return 1
}

# What to do for a Python, on this system, in the words of its own programs.
python_help() {
  # (On a Mac without Xcode's tools `python3` is a stand-in that asks for them; it says no version.)
  had=$(python3 -c 'import platform; print(platform.python_version())' 2>/dev/null || true)
  if [ -n "$had" ]; then say "standards needs Python 3.11 or newer. This computer has $had."; else say "standards needs Python 3.11 or newer, and this computer has none."; fi
  say ""
  case $(uname -s) in
    Darwin)
      say "On this Mac: install Python"
      say "  1. Open https://www.python.org/downloads and press the yellow button."
      say "  2. Open the file it downloaded, and press Continue until it is done."
      say "  Then:     run the same line again."
      say "  If not:   with Homebrew it is \`brew install python\`."
      ;;
    *)
      say "On this computer: install Python"
      # shellcheck disable=SC1091
      id=$(. /etc/os-release 2>/dev/null && printf '%s %s' "${ID:-}" "${ID_LIKE:-}") || id=""
      case " $id " in
        *" debian "* | *" ubuntu "*) say "  1. \`sudo apt-get update && sudo apt-get install -y python3\`" ;;
        *" fedora "* | *" rhel "* | *" centos "*) say "  1. \`sudo dnf install -y python3.12\`" ;;
        *" arch "*) say "  1. \`sudo pacman -S --needed python\`" ;;
        *" suse "* | *" opensuse "*) say "  1. \`sudo zypper install -y python312\`" ;;
        *" alpine "*) say "  1. \`apk add python3\`" ;;
        *) say "  1. Install Python 3.11 or newer with this system's own programs, or from https://www.python.org/downloads." ;;
      esac
      say "  Then:     run the same line again."
      ;;
  esac
}

# All of it is in a function that the last line calls, so that a download cut short runs nothing.
main() {
  from=${STANDARDS_RELEASE:-https://github.com/prabhask5/standards/releases}
  source=${STANDARDS_SOURCE:-https://codeload.github.com/prabhask5/standards/tar.gz}
  version=${STANDARDS_VERSION:-}
  lib=${STANDARDS_LIB_DIR:-$HOME/.local/share/standards}
  dir=${STANDARDS_INSTALL_DIR:-$HOME/.local/bin}
  command=$lib/agents/bin/standards

  python=$(find_python) || { python_help; exit 1; }

  # What somebody else put there stays: a devbox links the command from its agent kit, and keeps it current.
  if [ -e "$dir/standards" ] || [ -h "$dir/standards" ]; then
    [ "$(readlink "$dir/standards" || true)" = "$command" ] ||
      die "$dir/standards is there already and is not from this script. On a devbox it comes with the agent kit and updates by itself. Otherwise remove it, or set STANDARDS_INSTALL_DIR."
  fi
  if [ -e "$lib" ] && [ ! -f "$lib/release.json" ] && [ ! -d "$lib/.git" ]; then
    die "$lib is there already and is not from this script. Remove it, or set STANDARDS_LIB_DIR."
  fi

  if [ -d "$lib/.git" ] && command -v git >/dev/null 2>&1 && [ -n "$(git -C "$lib" status --porcelain --untracked-files=no 2>/dev/null)" ]; then
    die "$lib has changes of yours. Commit them elsewhere or undo them, then run this again."
  fi

  new=$(mktemp -d "${TMPDIR:-/tmp}/standards.XXXXXX")
  trap 'rm -rf "$new"' EXIT INT TERM
  say "Downloading standards…"
  checked=
  case $version in
    "") files=$from/latest/download ;;
    v[0-9]*.[0-9]*.[0-9]*) files=$from/download/$version ;;
    [0-9]*.[0-9]*.[0-9]*) version=v$version files=$from/download/$version ;;
    *) files= ;;
  esac
  for try in 1 2 3; do
    # (Where there is no release, or no release is asked for, GitHub packs the files as they are.)
    if [ -z "$files" ] || ! curl -fsSL --retry 3 "$files/standards.tar.gz" -o "$new/standards.tar.gz" 2>/dev/null; then
      curl -fsSL --retry 3 "$source/${version:-v2}" -o "$new/standards.tar.gz" || die "${version:-It} could not be downloaded from $source. Is this computer online?"
      break
    fi
    # (A release may come between the two. Whoever is caught by one tries once more.)
    curl -fsSL --retry 3 "$files/SHA256SUMS" -o "$new/SHA256SUMS" || die "It could not be downloaded from $files. Is this computer online?"
    "$python" -c 'import hashlib, sys; d = sys.argv[1]; sys.exit(hashlib.sha256(open(d + "/standards.tar.gz", "rb").read()).hexdigest() + "  standards.tar.gz" not in open(d + "/SHA256SUMS").read().splitlines())' "$new" && checked=1 && break
    [ "$try" -lt 3 ] || die "What was downloaded is not what standards' own CI built. Nothing was installed."
    sleep "${STANDARDS_PAUSE:-5}"
  done
  mkdir "$new/standards"
  tar -xzf "$new/standards.tar.gz" -C "$new/standards" --strip-components 1
  [ -x "$new/standards/agents/bin/standards" ] || die "${version:-What was downloaded} has no command to install."
  [ -f "$new/standards/release.json" ] || printf '{"commit": "%s", "version": "%s"}\n' "${version:-v2}" "${version:-v2}" >"$new/standards/release.json"
  version=$("$python" -c 'import json, sys; print(json.load(open(sys.argv[1]))["version"])' "$new/standards/release.json")
  ok "Downloaded standards $version"
  [ -z "$checked" ] || ok "Checked: it is what standards' own CI built, byte for byte"

  # The Python it was tried with is the one it starts with.
  printf '%s\n' "$python" >"$new/standards/python"
  mkdir -p "$(dirname "$lib")" "$dir"
  rm -rf "$lib.old"
  [ ! -e "$lib" ] || mv "$lib" "$lib.old"
  mv "$new/standards" "$lib"
  rm -rf "$lib.old"
  [ -h "$dir/standards" ] || ln -s "$command" "$dir/standards"
  if [ -n "${STANDARDS_UPDATES:-}" ]; then
    ok "Updated: $STANDARDS_UPDATES is now $version"
    return
  fi
  ok "Installed as $dir/standards"

  say ""
  case :$PATH: in
    *:"$dir":*) say "Next: \`standards setup\`" ;;
    *) say "$dir is not on your PATH yet. Add this line to your shell's profile (~/.zshrc on a Mac, ~/.bashrc on Linux) and open a new terminal:"
       say "  export PATH=\"$dir:\$PATH\""
       say "Next: \`standards setup\`" ;;
  esac
}

main

#!/bin/sh
# Installs the `standards` command on your computer (macOS or Linux), without root:
#   curl -fsSL https://get.prabhas.io/standards/install.sh | sh
# That is this file as it is in the repository. Run it again to update.
#   STANDARDS_VERSION      a tag or commit other than the one repositories call (default v2)
#   STANDARDS_LIB_DIR      where it is kept (default ~/.local/share/standards)
#   STANDARDS_INSTALL_DIR  where the command is linked from (default ~/.local/bin)
#   STANDARDS_REPOSITORY   where it comes from (default: the repository on GitHub)
set -eu

say() { printf '%s\n' "$*"; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

# All of it is in a function that the last line calls, so that a download cut short runs nothing.
main() {
  repository=${STANDARDS_REPOSITORY:-https://github.com/prabhask5/standards}
  version=${STANDARDS_VERSION:-v2}
  lib=${STANDARDS_LIB_DIR:-$HOME/.local/share/standards}
  dir=${STANDARDS_INSTALL_DIR:-$HOME/.local/bin}
  command=$lib/agents/bin/standards

  command -v git >/dev/null 2>&1 || die "git is needed."
  command -v python3 >/dev/null 2>&1 || die "Python 3.11 or newer is needed, and there is no python3 here."
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' ||
    die "Python 3.11 or newer is needed; python3 here is $(python3 -c 'import platform; print(platform.python_version())')."

  # What somebody else put there stays: a devbox links the command from its agent kit, and keeps it current.
  if [ -e "$dir/standards" ] || [ -h "$dir/standards" ]; then
    [ "$(readlink "$dir/standards" || true)" = "$command" ] ||
      die "$dir/standards is there already and is not from this script. On a devbox it comes with the agent kit and updates by itself. Otherwise remove it, or set STANDARDS_INSTALL_DIR."
  fi
  if [ -e "$lib" ] && [ ! -d "$lib/.git" ]; then
    die "$lib is there already and is not from this script. Remove it, or set STANDARDS_LIB_DIR."
  fi
  if [ -d "$lib/.git" ] && [ -n "$(git -C "$lib" status --porcelain --untracked-files=no)" ]; then
    die "$lib has changes of yours. Commit them elsewhere or undo them, then run this again."
  fi

  say "Downloading standards ($version)…"
  mkdir -p "$lib" "$dir"
  [ -d "$lib/.git" ] || git -C "$lib" init -q
  git -C "$lib" fetch -q --depth 1 "$repository" "$version" || die "could not download $version from $repository."
  git -C "$lib" -c core.hooksPath=/dev/null -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
  [ -x "$command" ] || die "$version of $repository has no command to install."
  [ -h "$dir/standards" ] || ln -s "$command" "$dir/standards"

  say "Installed $dir/standards ($(git -C "$lib" log -1 --format='%h, %cs'))."
  case :$PATH: in
    *:"$dir":*) say "In a repository, run: standards check" ;;
    *) say "$dir is not on your PATH yet. Add this line to your shell's profile (~/.zshrc on a Mac, ~/.bashrc on Linux) and open a new terminal:"
       say "  export PATH=\"$dir:\$PATH\"" ;;
  esac
}

main

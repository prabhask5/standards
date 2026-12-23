# shellcheck shell=bash
# What every script that runs inside a test's virtual machine may use (ARCHITECTURE.md § Virtual machines). It is
# at /root/standards.sh: `. /root/standards.sh`.
#
#   $OUTSIDE       a page beyond the machine's own network: what a way out is tested with
#   $SYSTEMS       the systems of the scenario's machines, in order ("ubuntu fedora")
#   native PKG…    install packages with this system's package manager, asked again when a mirror stalls
#   thrice CMD…    try a command that asks something outside again, twice
#   firewall_here  firewalld, or file where no firewall program runs
#   selinux_here   enforcing or off
#   versions       what this system runs, printed
# shellcheck disable=SC1091
. /etc/os-release
export DEBIAN_FRONTEND=noninteractive
case "$ID" in
  ubuntu | debian) manager=apt ;;
  fedora | rocky | almalinux | centos | rhel) manager=dnf ;;
  arch) manager=pacman ;;
  opensuse*) manager=zypper ;;
  *) echo "standards does not know the system $ID" >&2; exit 1 ;;
esac

# The second wait is long enough for a mirror to finish what it was in the middle of.
thrice() {
  "$@" || { sleep 30; "$@"; } || { sleep 180; "$@"; }
}

native() {
  case $manager in
    apt) thrice apt-get install -y -q "$@" ;;
    dnf) thrice dnf install -y -q "$@" ;;
    pacman) thrice pacman -S --noconfirm --needed "$@" ;;
    zypper) thrice zypper --non-interactive install "$@" ;;
  esac
}

firewall_here() {
  if systemctl is-active --quiet firewalld 2>/dev/null; then echo firewalld; else echo file; fi
}

selinux_here() {
  if [ -e /sys/fs/selinux/enforce ] && [ "$(cat /sys/fs/selinux/enforce)" = 1 ]; then echo enforcing; else echo off; fi
}

versions() {
  echo "---- $PRETTY_NAME"
  echo "kernel    $(uname -r)"
  echo "systemd   $(systemctl --version | head -n 1)"
  echo "selinux   $(selinux_here)"
  if command -v firewall-cmd >/dev/null 2>&1; then echo "firewalld $(firewall-cmd --version 2>/dev/null || echo 'installed, not running')"; fi
  if command -v ufw >/dev/null 2>&1; then echo "ufw       $(ufw version 2>/dev/null | head -n 1)"; fi
  if command -v iptables >/dev/null 2>&1; then echo "iptables  $(iptables --version)"; fi
  if command -v nft >/dev/null 2>&1; then echo "nft       $(nft --version)"; fi
  if command -v docker >/dev/null 2>&1; then echo "docker    $(docker version --format '{{.Server.Version}}' 2>/dev/null || docker --version)"; fi
  echo "----"
}

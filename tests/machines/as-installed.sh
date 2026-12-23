#!/usr/bin/env bash
# What an installed system has is on, and the way out is there.
set -euxo pipefail
# shellcheck source=ci/machine/standards.sh
. /root/standards.sh
versions
systemctl is-active sshd || systemctl is-active ssh
case $ID in
  fedora | rocky | opensuse*) [ "$(firewall_here)" = firewalld ] ;;
  *) [ "$(firewall_here)" = file ] ;;
esac
[ "$(curl -fsS "$OUTSIDE")" = outside ]
[ -n "$SYSTEMS" ]
# a package comes, whatever its mirror does
native tree
tree --version

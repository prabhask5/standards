#!/usr/bin/env bash
# here.sh write|read <words>: the words keep their shape on the way in, and a file on the way over.
set -euo pipefail
case $1 in
  write) mkdir -p /srv/kept/inside && echo "$2" > /srv/kept/inside/words && chmod 0600 /srv/kept/inside/words ;;
  read) [ "$(cat /srv/kept/inside/words)" = "$2" ] && [ "$(stat -c %a /srv/kept/inside/words)" = 600 ] ;;
esac

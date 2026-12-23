#!/usr/bin/env bash
# Docker as this system ships it pulls through the gateway, and a container reaches the outside.
set -euxo pipefail
# shellcheck source=ci/machine/standards.sh
. /root/standards.sh
case $manager in
  apt) native docker.io ;;
  dnf)
    if [ "$ID" = rocky ]; then
      thrice curl -fsSL -m 60 https://download.docker.com/linux/rhel/docker-ce.repo -o /etc/yum.repos.d/docker-ce.repo
      native docker-ce
    else
      native moby-engine
    fi ;;
  *) native docker ;;
esac
systemctl enable --now docker
thrice docker run -d --name stays --restart unless-stopped busybox:1.37 sleep 100000
docker info --format '{{.RegistryConfig.Mirrors}}' | grep 10.87.0.1
docker exec stays wget -q -T 20 -O - "$OUTSIDE" | grep outside

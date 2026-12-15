#!/bin/bash
# First boot: packages and the account the demo runs as. scripts/deploy-host.sh does the rest.
set -eux
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3-venv python3-pip caddy rsync sqlite3
snap install aws-cli --classic
useradd --system --create-home --home-dir /opt/pennmed --shell /usr/sbin/nologin pennmed || true
install -d -o pennmed -g pennmed /opt/pennmed/app
touch /var/lib/cloud/instance/demo-host-ready

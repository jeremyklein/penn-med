#!/bin/sh
# Put this checkout on the hosted demo machine and restart it.
# Usage: scripts/deploy-host.sh [--with-db]
#   --with-db   also replace the host's database with a copy of the local one (run history included)
# Reads the host's address and names from Terraform (terraform/envs/dev). Secrets go from the local, git-ignored
# files to Parameter Store (SecureString) and the host reads them with its own role.
set -eu
cd "$(dirname "$0")/.."
WITH_DB=""; [ "${1:-}" = "--with-db" ] && WITH_DB=1
REGION=us-east-2; PREFIX=/pennmed-demo/dev
out() { terraform -chdir=terraform/envs/dev output -raw "$1"; }
IP=$(out public_ip); APP_URL=$(out app_url); TOOLS_URL=$(out tools_url)
CDN_URL=$(out pages_cdn_url)
APP_HOST=${APP_URL#https://}; TOOLS_HOST=${TOOLS_URL#https://}
SSH="ssh -o StrictHostKeyChecking=accept-new ubuntu@$IP"

# The shared password for the pages: made once, kept in .env.
grep -q '^DEMO_HOST_PASSWORD=' .env || printf 'DEMO_HOST_USER=penn\nDEMO_HOST_PASSWORD=%s\n' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(12))')" >> .env

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT; chmod 700 "$TMP"
# Only what the hosted app uses: the Anypoint sign-in behind the revoke buttons, and the model endpoint.
grep -E '^(ANYPOINT_|AOAI_)' env.txt > "$TMP/env-txt"
grep -v -E '^(SOR_UPSTREAM_URL|DEMO_HOST_)' .env > "$TMP/dot-env"
echo "SOR_UPSTREAM_URL=$TOOLS_URL/sor" >> "$TMP/dot-env"
grep '^DEMO_HOST_USER=' .env | cut -d= -f2- | tr -d '\n' > "$TMP/site-user"
grep '^DEMO_HOST_PASSWORD=' .env | cut -d= -f2- | tr -d '\n' > "$TMP/site-password"
cp .signing_key "$TMP/signing-key"; cp .api_token_key.pem "$TMP/api-token-key"
for name in env-txt dot-env site-user site-password signing-key api-token-key; do
  aws ssm put-parameter --region "$REGION" --name "$PREFIX/$name" --type SecureString --overwrite \
    --value "file://$TMP/$name" --query Version --output text >/dev/null
done
echo "configuration stored under $PREFIX"

$SSH 'until [ -f /var/lib/cloud/instance/demo-host-ready ]; do sleep 5; done'
rsync -az --delete --rsync-path="sudo rsync" -e "ssh -o StrictHostKeyChecking=accept-new" \
  --exclude .git --exclude .venv --exclude '__pycache__' --exclude '.pytest_cache' --exclude '.ruff_cache' \
  --exclude 'db.sqlite3*' --exclude env.txt --exclude .env --exclude .signing_key --exclude .api_token_key.pem \
  --exclude 'exports/video' --exclude 'exports/*.mp4' --exclude 'exports/*.zip' --exclude 'exports/*.sqlite3' --exclude 'exports/session-*.json' \
  --exclude '*.pdf' --exclude 'agent-network/*/target' --exclude terraform --exclude .claude \
  ./ "ubuntu@$IP:/opt/pennmed/app/"
if [ -n "$WITH_DB" ]; then
  sqlite3 db.sqlite3 ".backup '$TMP/db.sqlite3'"
  rsync -az --rsync-path="sudo rsync" -e ssh "$TMP/db.sqlite3" "ubuntu@$IP:/opt/pennmed/incoming.sqlite3"
fi
$SSH "sudo APP_HOST=$APP_HOST TOOLS_HOST=$TOOLS_HOST CDN_URL=$CDN_URL PARAMETER_PREFIX=$PREFIX AWS_REGION=$REGION bash /opt/pennmed/app/deploy/host-setup.sh"
echo "pages: $CDN_URL (or $APP_URL)   tools server: $TOOLS_URL"

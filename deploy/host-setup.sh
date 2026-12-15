#!/bin/bash
# Runs on the host as root, from scripts/deploy-host.sh. Reads its configuration from Parameter Store with the
# instance's own role, so no secret travels on a command line.
set -euo pipefail
: "${APP_HOST:?}" "${TOOLS_HOST:?}" "${PARAMETER_PREFIX:?}" "${AWS_REGION:?}"
APP=/opt/pennmed/app
umask 077

get() { aws ssm get-parameter --region "$AWS_REGION" --with-decryption --name "$PARAMETER_PREFIX/$1" --query Parameter.Value --output text; }

get env-txt > "$APP/env.txt"
get dot-env > "$APP/.env"
get signing-key > "$APP/.signing_key"
get api-token-key > "$APP/.api_token_key.pem"

cat > /opt/pennmed/host.env <<ENV
DJANGO_ALLOWED_HOSTS=$APP_HOST,127.0.0.1,localhost
DJANGO_BEHIND_PROXY=1
DJANGO_CSRF_TRUSTED_ORIGINS=https://$APP_HOST${CDN_URL:+,$CDN_URL}
PYTHONUNBUFFERED=1
ENV

if [ -f /opt/pennmed/incoming.sqlite3 ]; then
  systemctl stop pennmed-web pennmed-tools 2>/dev/null || true
  rm -f "$APP"/db.sqlite3 "$APP"/db.sqlite3-shm "$APP"/db.sqlite3-wal
  mv /opt/pennmed/incoming.sqlite3 "$APP/db.sqlite3"
fi
mkdir -p "$APP/exports"
chown -R pennmed:pennmed /opt/pennmed

umask 022
[ -x "$APP/.venv/bin/python" ] || sudo -u pennmed python3 -m venv "$APP/.venv"
sudo -u pennmed "$APP/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$APP/requirements.txt"
(cd "$APP" && sudo -u pennmed .venv/bin/python manage.py migrate --no-input)

# The film and its captions (WebVTT made from the .srt), where Caddy can read them.
install -d -m 755 /var/www/pennmed-media
for film in "$APP"/docs/*.mp4; do
  [ -f "$film" ] || continue
  install -m 644 "$film" /var/www/pennmed-media/
  srt="${film%.mp4}.srt"
  [ -f "$srt" ] && { echo WEBVTT; echo; sed -E 's/([0-9]{2}:[0-9]{2}:[0-9]{2}),([0-9]{3})/\1.\2/g' "$srt"; } > "/var/www/pennmed-media/$(basename "${film%.mp4}").vtt"
done
chmod -R a+rX /var/www/pennmed-media

HASH=$(caddy hash-password --plaintext "$(get site-password)")
sed -e "s|__APP_HOST__|$APP_HOST|" -e "s|__TOOLS_HOST__|$TOOLS_HOST|" -e "s|__SITE_USER__|$(get site-user)|" \
    -e "s|__SITE_HASH__|$HASH|" "$APP/deploy/Caddyfile.tmpl" > /etc/caddy/Caddyfile
chown root:caddy /etc/caddy/Caddyfile && chmod 640 /etc/caddy/Caddyfile

install -m 644 "$APP/deploy/pennmed-web.service" "$APP/deploy/pennmed-tools.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --quiet pennmed-web pennmed-tools caddy
systemctl restart pennmed-web pennmed-tools
systemctl reload caddy || systemctl restart caddy
sleep 3
systemctl is-active pennmed-web pennmed-tools caddy

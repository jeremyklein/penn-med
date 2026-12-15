#!/bin/sh
# Build and deploy one agent network to the Sandbox gateway.
# Usage: scripts/deploy-network.sh <patient-front-door|nightly-outreach> <tools-server-public-url>
# Needs scripts/anypoint-login.sh to have been run once. Reads the model endpoint from env.txt.
set -e
cd "$(dirname "$0")/.."
PROJECT=$1; TOOLS_URL=$2
[ -n "$PROJECT" ] && [ -n "$TOOLS_URL" ] || { echo "usage: $0 <project> <tools-url>" >&2; exit 2; }
AGENT=scheduling-agent; [ "$PROJECT" = "nightly-outreach" ] && AGENT=outreach-agent
. .venv/bin/activate
set -a; . ./env.txt; . ./.env; set +a
TOKEN=$(python manage.py issue_agent_token "$AGENT" --hours 240)
OBO=""; [ "$PROJECT" = "patient-front-door" ] && OBO="--property obo.tokenEndpoint:${TOOLS_URL}/oauth/token --property obo.clientSecret:${OBO_CLIENT_SECRET}"
unset ANYPOINT_USERNAME ANYPOINT_PASSWORD   # the CLI uses its own stored sign-in
scripts/af agent-network project build --path "agent-network/$PROJECT" </dev/null
scripts/af agent-network project deploy --path "agent-network/$PROJECT" -g "${ANYPOINT_GATEWAY:-agent-shared-network-gw}" \
  --property "llm.url:${AOAI_EMBEDDINGS_URL%/embeddings}" --property "llm.apiKey:${AOAI_PROXY_TOKEN}" \
  --property "pennmedTools.url:${TOOLS_URL}" --property "pennmedTools.token:${TOKEN}" $OBO </dev/null

#!/bin/sh
# One-time sign-in for the Agent Network CLI, using the workshop account in env.txt.
# Stores the credentials in the CLI's own config file (plain text, in ~/Library/Preferences/@mulesoft/).
# Remove them afterwards with: scripts/af conf -d username; scripts/af conf -d password
set -e
cd "$(dirname "$0")/.."
set -a; . ./env.txt; set +a
scripts/af conf username "$ANYPOINT_USERNAME" >/dev/null
scripts/af conf password "$ANYPOINT_PASSWORD" >/dev/null
scripts/af conf organization "${ANYPOINT_ORG:?set ANYPOINT_ORG in env.txt}" >/dev/null
scripts/af conf environment Sandbox >/dev/null
echo "Agent Network CLI configured for org $ANYPOINT_ORG (Sandbox)."

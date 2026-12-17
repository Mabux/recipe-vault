#!/bin/sh
# Runs before nginx starts (official nginx image). Refuse to start without a
# usable login: an empty APP_PASSWORD or APP_SESSION_SECRET would let anyone in.
set -eu
fail() { echo "recipe-vault: $1" >&2; exit 1; }
[ -n "${APP_PASSWORD:-}" ] || fail "APP_PASSWORD is not set (the password for the app login)"
[ "${#APP_SESSION_SECRET}" -ge 32 ] 2>/dev/null || fail "APP_SESSION_SECRET must be at least 32 characters (e.g. openssl rand -hex 32)"
# Both values end up in nginx.conf (envsubst) and in an HTTP header / cookie
case "$APP_PASSWORD$APP_SESSION_SECRET" in
  *[!A-Za-z0-9._!-]*) fail "APP_PASSWORD and APP_SESSION_SECRET may only contain letters, digits and . _ ! -" ;;
esac

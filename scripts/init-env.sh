#!/bin/sh
# Creates .env from .env.example and fills JWT_SECRET and POSTGRES_PASSWORD with random values.
# Usage: sh scripts/init-env.sh
# An existing .env is never overwritten.
set -eu

cd "$(dirname "$0")/.."

if [ -f .env ]; then
  echo ".env already exists - nothing changed. Delete it first if you want a fresh one." >&2
  exit 1
fi

random_hex() {
  # $1 = number of random bytes
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$1"
  else
    head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'
  fi
}

jwt=$(random_hex 32)
db=$(random_hex 16)

awk -v jwt="$jwt" -v db="$db" '
  /^JWT_SECRET=/        { print "JWT_SECRET=" jwt; next }
  /^POSTGRES_PASSWORD=/ { print "POSTGRES_PASSWORD=" db; next }
  /^# DATABASE_URL=/    { print "DATABASE_URL=postgresql://circleos:" db "@localhost:5432/circleos"; next }
  { print }
' .env.example > .env

chmod 600 .env 2>/dev/null || true
echo ".env created with random JWT_SECRET and POSTGRES_PASSWORD."
echo "Next: docker compose up --build -d"

#!/bin/sh
set -eu
cd "$(dirname -- "$0")"
case "${1:-up}" in
  up) docker compose up --build -d --wait ;;
  stop) docker compose stop ;;
  *) printf '%s\n' 'Usage: ./start.sh [up|stop]' >&2; exit 2 ;;
esac

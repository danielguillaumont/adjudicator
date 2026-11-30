#!/bin/sh
# Container entrypoint: migrate, optionally seed the fictional demo, then serve.
# Inside the container the API listens on all interfaces; docker-compose.yml
# publishes it on 127.0.0.1 only.
set -eu
adj db upgrade
if [ "${ADJ_DEMO:-0}" = "1" ]; then
  adj demo seed --apply
fi
exec adj serve --host 0.0.0.0 --port 8000 --published-on-loopback

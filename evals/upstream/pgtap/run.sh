#!/bin/sh
# Build pgTAP at the pinned commit inside a disposable postgres:16 container, run the
# tenant-isolation matrix against the correct policies and three planted defects, then
# remove the container. Usage: run.sh WORKDIR   (the source tarball is downloaded there)
set -eu
PIN=21ceed193bf370892d530c5115680839ee322851
NAME=evidence-pgtap
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${1:?usage: run.sh WORKDIR}
mkdir -p "$WORK"

python3 -I -c "
import sys, urllib.request
urllib.request.urlretrieve('https://codeload.github.com/theory/pgtap/tar.gz/$PIN', sys.argv[1])
" "$WORK/pgtap.tar.gz"

docker rm -f "$NAME" >/dev/null 2>&1 || true
# No published ports: the database is reachable only through docker exec.
docker run -d --name "$NAME" -e POSTGRES_PASSWORD=synthetic-local-only postgres:16 >/dev/null
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT

docker cp "$WORK/pgtap.tar.gz" "$NAME:/tmp/pgtap.tar.gz"
docker exec "$NAME" mkdir -p /t
for f in schema.sql tests.sql broken_insert_policy.sql broken_update_policy.sql \
         broken_update_and_select_policy.sql; do
  docker cp "$HERE/$f" "$NAME:/t/$f"
done
docker exec "$NAME" sh -c '
  set -e
  apt-get update -qq >/dev/null
  apt-get install -y -qq make patch postgresql-server-dev-16 libtap-parser-sourcehandler-pgtap-perl >/dev/null 2>&1
  mkdir /tmp/pgtap && tar xzf /tmp/pgtap.tar.gz -C /tmp/pgtap --strip-components=1
  cd /tmp/pgtap && make >/dev/null 2>&1 && make install >/dev/null 2>&1
  until pg_isready -q -U postgres; do sleep 1; done
  psql -U postgres -q -c "create database isolation"
'

echo "## versions"
docker exec "$NAME" psql -U postgres -d isolation -X -q -A -t -c "create extension pgtap" \
  -c "select 'pgtap ' || extversion from pg_extension where extname = 'pgtap'" \
  -c "select 'server ' || current_setting('server_version')"
docker exec "$NAME" pg_prove --version

for variant in correct broken_insert_policy broken_update_policy broken_update_and_select_policy; do
  echo "## $variant"
  docker exec "$NAME" psql -U postgres -d isolation -X -q -v ON_ERROR_STOP=1 -f /t/schema.sql 2>/dev/null
  if [ "$variant" != correct ]; then
    docker exec "$NAME" psql -U postgres -d isolation -X -q -v ON_ERROR_STOP=1 -f "/t/$variant.sql"
  fi
  set +e
  docker exec "$NAME" psql -U postgres -d isolation -X -q -A -t -f /t/tests.sql | grep -E "^(not ok|1\.\.|# Looks)"
  docker exec "$NAME" psql -U postgres -d isolation -X -q -A -t -f /t/tests.sql >/dev/null
  echo "psql exit: $?"
  docker exec "$NAME" pg_prove -U postgres -d isolation /t/tests.sql | grep -E "Failed tests|^Result"
  docker exec "$NAME" pg_prove -U postgres -d isolation /t/tests.sql >/dev/null 2>&1
  echo "pg_prove exit: $?"
  set -e
  echo "post-state: $(docker exec "$NAME" psql -U postgres -d isolation -X -q -A -t \
    -c "select string_agg(id || ':' || tenant_id, ',' order by id) from notes")"
done

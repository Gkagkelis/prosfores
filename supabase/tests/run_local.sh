#!/usr/bin/env bash
# Creates a throwaway database on a LOCAL Postgres, applies the migrations and
# runs the rule and concurrency tests. Never point this at Supabase.
# Usage: PGHOST=/path/to/socket PGPORT=5499 supabase/tests/run_local.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
db="prosfores_test_$$"
P="psql -U postgres -v ON_ERROR_STOP=1 -q"
$P -c "create database $db" >/dev/null
trap '$P -c "drop database if exists $db" >/dev/null' EXIT
$P -d "$db" -f "$here/00_local_shim.sql" 2>&1 | grep -v NOTICE || true
for m in "$here"/../migrations/*.sql; do $P -d "$db" -f "$m" 2>&1 | grep -v NOTICE || true; done
$P -d "$db" -f "$here/01_rules.sql"
PSQL="psql -U postgres -d $db" "$here/02_concurrency.sh"

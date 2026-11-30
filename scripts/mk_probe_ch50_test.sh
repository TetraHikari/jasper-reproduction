#!/usr/bin/env bash
# Wait for the ch50_test build, then add the freshness probe table.
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
until grep -q BUILD_S $R/logs/step3/apply_ch50_test.log; do sleep 5; done
mysql -h 127.0.0.1 -P 4000 -u root ch50_test -e "CREATE TABLE IF NOT EXISTS fresh_probe (id BIGINT PRIMARY KEY, ts DOUBLE); ALTER TABLE fresh_probe SET TIFLASH REPLICA 1;"
echo probe_ok

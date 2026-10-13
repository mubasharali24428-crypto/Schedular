#!/usr/bin/env bash
# Post-deploy smoke: three anonymous probes against the running app, exit 1 on the first miss.
#   /healthz/  200  liveness
#   /readyz/   200  readiness
#   /publish/  302  a gated page redirects an anonymous caller to login. A 200 here means the
#                   access gate is OFF (DEBUG on, or SCHED_REQUIRE_LOGIN=0): the deploy is wide open.
# When EXPECT_COMMIT is set, /healthz/ must also report that commit: the process answering is
# running the code just deployed (a deploy whose restart never happened keeps serving old code).
# APP_URL overrides the base URL (default http://127.0.0.1:8001); PYTHON the interpreter.
set -euo pipefail

APP_URL=${APP_URL:-http://127.0.0.1:8001}
PYTHON=${PYTHON:-python}

# http.client never follows redirects, so a 302 is reported as a 302 (curl -L / urlopen would
# chase it to the login page and report 200).
status() {
  "$PYTHON" - "$1" <<'PY'
import http.client, sys, urllib.parse

u = urllib.parse.urlsplit(sys.argv[1])
connect = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
conn = connect(u.hostname, u.port, timeout=5)
try:
    conn.request("GET", u.path or "/")
    print(conn.getresponse().status)
except Exception:
    print("000")
PY
}

expect() {  # expect CODE PATH WHY
  code=$(status "${APP_URL}$2")
  echo "${code} ${APP_URL}$2"
  [ "$code" = "$1" ] || { echo "FAIL: $2 returned ${code}, expected $1 ($3)"; exit 1; }
}

expect 200 /healthz/ "liveness"
expect 200 /readyz/ "readiness"
expect 302 /publish/ "an anonymous caller must be redirected to login; 200 means the access gate is OFF"

if [ -n "${EXPECT_COMMIT:-}" ]; then
  got=$("$PYTHON" - "${APP_URL}/healthz/" <<'PY'
import json, sys, urllib.request
try:
    print(json.load(urllib.request.urlopen(sys.argv[1], timeout=5)).get("commit", ""))
except Exception:
    print("")
PY
)
  echo "commit ${got} (expected ${EXPECT_COMMIT})"
  [ "$got" = "$EXPECT_COMMIT" ] || { echo "FAIL: /healthz/ reports commit '${got}', expected ${EXPECT_COMMIT} (was the app restarted?)"; exit 1; }
fi

#!/usr/bin/env bash
set -euo pipefail
umask 077

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT
mkdir -p "$temporary/repo/.github/scripts" "$temporary/bin"
cp "$root/.github/scripts/scan-secrets.sh" "$temporary/repo/.github/scripts/"
printf '[]\n' > "$temporary/repo/.github/trufflehog-baseline.json"

export FIXTURE="$temporary/results.jsonl"
export ARGUMENTS="$temporary/arguments"
export GITHUB_EVENT_PATH="$temporary/event.json"
export GITHUB_EVENT_NAME=push
export GITHUB_ACTIONS=false
export PATH="$temporary/bin:$PATH"
printf '%s\n' '{"before":"before-commit","after":"after-commit"}' > "$GITHUB_EVENT_PATH"

cat > "$temporary/bin/docker" <<'SH'
#!/usr/bin/env bash
if [[ "$1" == info ]]; then
  printf 'linux/%s\n' "${DOCKER_ENGINE_ARCH:-aarch64}"
  exit 0
fi
printf '%s\n' "$@" > "$ARGUMENTS"
cat "$FIXTURE"
echo '{"msg":"finished scanning","chunks":1,"bytes":2,"trufflehog_version":"3.99.7"}' >&2
echo 'TEST_ONLY_REDACTED_FIXTURE' >&2
exit "${SCANNER_EXIT:-0}"
SH
chmod +x "$temporary/bin/docker"

check() {
  local expected=$1
  local name=$2
  shift 2
  local status=0
  bash "$temporary/repo/.github/scripts/scan-secrets.sh" "$@" > "$temporary/output" 2>&1 || status=$?
  if [[ "$status" != "$expected" ]]; then
    echo "FAIL: $name (expected exit $expected, got $status)" >&2
    cat "$temporary/output" >&2
    exit 1
  fi
  if grep -q 'TEST_ONLY_REDACTED_FIXTURE' "$temporary/output"; then
    echo "FAIL: detected value leaked to output" >&2
    exit 1
  fi
  echo "PASS: $name"
}

: > "$FIXTURE"
check 0 "clean scan"
DOCKER_DEFAULT_PLATFORM=linux/amd64 check 0 "native platform overrides application build platform"
grep -qx 'linux/arm64' "$ARGUMENTS"
DOCKER_ENGINE_ARCH=x86_64 check 0 "AMD64 engine uses native AMD64 scanner"
grep -qx 'linux/amd64' "$ARGUMENTS"
DOCKER_ENGINE_ARCH=unsupported check 1 "unsupported engine architecture fails explicitly"
grep -qx 'before-commit' "$ARGUMENTS"
grep -qx 'after-commit' "$ARGUMENTS"
grep -qx 'ghcr.io/trufflesecurity/trufflehog@sha256:0d003fc3abc4e1565eca8462b992001314de51451e96e3c44de80d116794d5d1' "$ARGUMENTS"
grep -qx -- '--no-verification' "$ARGUMENTS"
grep -qx -- '--fail-on-scan-errors' "$ARGUMENTS"

finding='{
  "DetectorName": "SyntheticTestDetector",
  "Verified": false,
  "Raw": "TEST_ONLY_REDACTED_FIXTURE",
  "RawV2": "TEST_ONLY_REDACTED_FIXTURE",
  "SourceMetadata": {"Data": {"Git": {
    "commit": "finding-commit",
    "file": "fixture.txt",
    "line": 1
  }}}
}'
finding=$(printf '%s\n' "$finding" | jq -c .)
hash=$(printf '%s' 'TEST_ONLY_REDACTED_FIXTURE' | node -e '
  const crypto = require("node:crypto");
  const fs = require("node:fs");
  console.log(crypto.createHash("sha256").update(fs.readFileSync(0)).digest("hex"));
')
printf '%s\n' "$finding" > "$FIXTURE"

jq -n --arg hash "$hash" '[
  {
    detector: "SyntheticTestDetector",
    commit: "finding-commit",
    file: "fixture.txt",
    raw_sha256: $hash,
    reason: "Synthetic test finding."
  }
]' > "$temporary/repo/.github/trufflehog-baseline.json"
cp "$temporary/repo/.github/trufflehog-baseline.json" "$temporary/baseline.json"
check 0 "exact baseline match"
grep -q '"baselined":true' "$temporary/output"

for field in raw_sha256 detector file commit; do
  jq --arg field "$field" '.[0][$field] = (if $field == "raw_sha256" then ("0" * 64) else "different" end)' \
    "$temporary/baseline.json" > "$temporary/repo/.github/trufflehog-baseline.json"
  check 1 "changed $field is not baselined"
done
jq '.[0].commit = "*"' "$temporary/baseline.json" > "$temporary/repo/.github/trufflehog-baseline.json"
check 0 "reviewed wildcard matches the same detector, file, and value"
printf '%s\n' "$finding" | jq -c '.Verified = true' > "$FIXTURE"
check 1 "verified findings cannot be baselined"
printf '%s\n' "$finding" > "$FIXTURE"

SCANNER_EXIT=125 check 125 "scanner failure propagated without diagnostics"
check 0 "retained output" --output-dir "$temporary/private"
node - "$temporary/private" <<'JS'
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const directory = process.argv[2];
assert.equal(fs.statSync(directory).mode & 0o777, 0o700);
for (const name of fs.readdirSync(directory)) {
  assert.equal(fs.statSync(path.join(directory, name)).mode & 0o777, 0o600);
}
assert.doesNotMatch(fs.readFileSync(path.join(directory, 'hashed.jsonl'), 'utf8'),
  /TEST_ONLY_REDACTED_FIXTURE|"Raw"|"RawV2"/);
JS
check 1 "existing output directory rejected" --output-dir "$temporary/private"
check 1 "output inside checkout rejected" --output-dir "$temporary/repo/private"
GITHUB_ACTIONS=true check 1 "CI cannot retain output" --output-dir "$temporary/ci-private"
GITHUB_ACTIONS=true check 1 "CI cannot use native scanner" --native

printf 'not json TEST_ONLY_REDACTED_FIXTURE\n' > "$FIXTURE"
check 1 "malformed scanner output fails without leakage"
printf '%s\n' "$finding" | jq -c 'del(.Raw)' > "$FIXTURE"
check 1 "missing raw value fails closed"
for field in file commit; do
  printf '%s\n' "$finding" | jq -c --arg field "$field" '.SourceMetadata.Data.Git[$field] = ""' > "$FIXTURE"
  check 1 "missing $field is reported but never baselined"
  grep -q '"location_complete":false' "$temporary/output"
  grep -q '"baselined":false' "$temporary/output"
  grep -q 'Scan completed, but unbaselined findings remain' "$temporary/output"
done
printf '%s\n' "$finding" | jq -c 'del(.SourceMetadata)' > "$FIXTURE"
check 1 "absent location metadata produces a complete report" --output-dir "$temporary/incomplete"
jq -e '.total == 1 and .baselined == 0 and (.findings | length == 1) and .details[0].location_complete == false' \
  "$temporary/incomplete/report.json" > /dev/null
printf '%s\n' "$finding" | jq -c 'del(.Verified)' > "$FIXTURE"
check 1 "missing verification status fails closed"
: > "$FIXTURE"
printf '{}\n' > "$temporary/repo/.github/trufflehog-baseline.json"
check 1 "malformed baseline fails closed"
printf '[]\n' > "$temporary/repo/.github/trufflehog-baseline.json"

printf '%s\n' '{"pull_request":{"base":{"sha":"pr-base"},"head":{"sha":"pr-head"}}}' > "$GITHUB_EVENT_PATH"
GITHUB_EVENT_NAME=pull_request check 0 "pull request range"
grep -qx 'pr-base' "$ARGUMENTS"
grep -qx 'pr-head' "$ARGUMENTS"
printf '%s\n' '{"before":"0000000000000000000000000000000000000000","after":"new-head"}' > "$GITHUB_EVENT_PATH"
check 0 "new branch scans all history"
if grep -qx -- '--since-commit' "$ARGUMENTS"; then exit 1; fi
GITHUB_EVENT_NAME=local check 0 "local all-ref scan"
if grep -qx -- '--branch' "$ARGUMENTS"; then exit 1; fi
printf '%s\n' '{"before":"same","after":"same"}' > "$GITHUB_EVENT_PATH"
check 1 "identical base and head rejected"
GITHUB_EVENT_NAME=unsupported check 1 "unsupported events fail explicitly"

echo "Secret scanning tests passed."

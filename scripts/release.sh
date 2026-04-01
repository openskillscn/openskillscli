#!/usr/bin/env bash
set -euo pipefail
# Usage: bash scripts/release.sh [--upload]
# Requires ossutil + OSS_BUCKET env var for --upload

UPLOAD=0
for arg in "$@"; do [[ "$arg" == "--upload" ]] && UPLOAD=1; done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST="${ROOT}/dist"
TARBALL="${DIST}/latest.tar.gz"

echo "Building package..."
rm -f "${TARBALL}"
mkdir -p "${DIST}"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "${STAGE}/cli/skill"

cp "${ROOT}/cli/skills_cli.py"            "${STAGE}/cli/"
cp "${ROOT}/cli/skills_upgrade.py"        "${STAGE}/cli/"
cp "${ROOT}/cli/install.sh"               "${STAGE}/cli/"
cp "${ROOT}/cli/version.json"             "${STAGE}/cli/"
cp "${ROOT}/cli/metadata.json"            "${STAGE}/cli/"
cp "${ROOT}/cli/skill/SKILL.md"           "${STAGE}/cli/skill/"
cp "${ROOT}/cli/skill/SKILL.preference.md" "${STAGE}/cli/skill/"

tar -czf "${TARBALL}" -C "${STAGE}" .
echo "Built: ${TARBALL} ($(du -sh "${TARBALL}" | cut -f1))"

if [[ "${UPLOAD}" -eq 1 ]]; then
  if [[ -z "${OSS_BUCKET:-}" ]]; then
    echo "Error: OSS_BUCKET env var not set." >&2
    exit 1
  fi
  VERSION="$(python3 -c "import json; print(json.load(open('${ROOT}/cli/version.json'))['version'])")"
  ossutil cp "${TARBALL}" "oss://${OSS_BUCKET}/install/latest.tar.gz" --force
  ossutil cp "${ROOT}/install.sh" "oss://${OSS_BUCKET}/install/install.sh" --force
  ossutil cp "${TARBALL}" "oss://${OSS_BUCKET}/install/${VERSION}.tar.gz" --force
  echo "Uploaded version ${VERSION} to oss://${OSS_BUCKET}/"
fi

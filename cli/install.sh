#!/usr/bin/env bash
set -euo pipefail

MODE="all"
SKILLS_PREF="default"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --cli-only)   MODE="cli";        shift ;;
    --skill-only) MODE="skill";      shift ;;
    --no-skills)  SKILLS_PREF="off"; shift ;;
    -h|--help)
      cat <<'USAGE'
Usage: install.sh [--cli-only|--skill-only] [--no-skills]

  (no flags)     Install CLI + workspace skill (default)
  --cli-only     Install CLI only, skip workspace skill
  --skill-only   Install workspace skill only (CLI not required)
  --no-skills    Install CLI, skip workspace skill
USAGE
      exit 0 ;;
    *) echo "Error: unknown argument: $1" >&2; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Support two archive layouts:
# 1) install.sh inside cli/: ./skills_cli.py is a sibling
# 2) install.sh at root: ./cli/skills_cli.py
if [[ -f "${SCRIPT_DIR}/skills_cli.py" ]]; then
  CLI_SRC="${SCRIPT_DIR}"
  SKILL_SRC="${SCRIPT_DIR}/skill"
else
  CLI_SRC="${SCRIPT_DIR}/cli"
  SKILL_SRC="${SCRIPT_DIR}/cli/skill"
fi

INSTALL_BASE="${HOME}/.openskills"
BIN_DIR="${HOME}/.local/bin"
WRAPPER="${BIN_DIR}/openskills"
FIND_SKILL_DIR="${HOME}/.claude/plugins/workspace/skills/find-skills"
PREF_SKILL_DIR="${HOME}/.claude/plugins/workspace/skills/openskills-preference"

install_cli() {
  if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 is required. Install it first:" >&2
    echo "  macOS:  brew install python3" >&2
    echo "  Ubuntu: sudo apt install python3" >&2
    exit 1
  fi

  mkdir -p "${INSTALL_BASE}" "${BIN_DIR}"
  cp "${CLI_SRC}/skills_cli.py"     "${INSTALL_BASE}/skills_cli.py"
  cp "${CLI_SRC}/skills_upgrade.py" "${INSTALL_BASE}/skills_upgrade.py"
  cp "${CLI_SRC}/version.json"      "${INSTALL_BASE}/version.json"
  cp "${CLI_SRC}/metadata.json"     "${INSTALL_BASE}/metadata.json"
  chmod +x "${INSTALL_BASE}/skills_cli.py"

  cat > "${WRAPPER}" << 'WRAPPER_EOF'
#!/usr/bin/env bash
set -euo pipefail
CLI="${HOME}/.openskills/skills_cli.py"
if [[ ! -f "${CLI}" ]]; then
  echo "Error: openskills CLI not found at ${CLI}" >&2
  echo "Re-run: curl -fsSL <url>/install.sh | bash" >&2
  exit 1
fi
exec python3 "${CLI}" "$@"
WRAPPER_EOF
  chmod +x "${WRAPPER}"
}

install_skill() {
  local find_src="${SKILL_SRC}/SKILL.md"
  local pref_src="${SKILL_SRC}/SKILL.preference.md"

  if [[ -f "${find_src}" ]]; then
    mkdir -p "${FIND_SKILL_DIR}"
    cp "${find_src}" "${FIND_SKILL_DIR}/SKILL.md"
    echo "  skill: ${FIND_SKILL_DIR}/SKILL.md"
  else
    echo "Warn: find-skills template not found; skipped." >&2
  fi

  if [[ -f "${pref_src}" ]]; then
    mkdir -p "${PREF_SKILL_DIR}"
    cp "${pref_src}" "${PREF_SKILL_DIR}/SKILL.md"
    echo "  skill: ${PREF_SKILL_DIR}/SKILL.md"
  fi
}

check_path() {
  if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    echo ""
    echo "  ⚠  ${BIN_DIR} is not in your PATH."
    echo "  Add to ~/.zshrc or ~/.bashrc:"
    echo '      export PATH="${HOME}/.local/bin:${PATH}"'
    echo "  Then: source ~/.zshrc"
  fi
}

# ── Main install logic ─────────────────────────────────────────────────────────

if [[ "${MODE}" == "all" || "${MODE}" == "cli" ]]; then
  install_cli
fi

if [[ "${MODE}" == "all" || "${MODE}" == "skill" ]]; then
  if [[ "${SKILLS_PREF}" != "off" ]]; then
    install_skill
  else
    echo "  skill: skipped (--no-skills)"
  fi
fi

# --skill-only: note if CLI is absent
if [[ "${MODE}" == "skill" ]] && [[ ! -f "${INSTALL_BASE}/skills_cli.py" ]]; then
  echo ""
  echo "  Note: CLI 未安装，运行不带参数的安装命令可一并安装"
fi

echo ""
echo "Install complete."
if [[ "${MODE}" != "skill" ]]; then
  echo "  cli: ${WRAPPER}"
fi
echo ""
echo "Quick start:"
if [[ "${MODE}" != "skill" ]]; then
  echo "  openskills search calendar"
  echo "  openskills install my-skill"
fi
check_path

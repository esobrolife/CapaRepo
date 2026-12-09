#!/usr/bin/env bash
set -euo pipefail

# CapaRepo 專案層級掛載腳本（方案 B）
# 支援：Codex (.agents/skills)、Antigravity/agy (.gemini/skills & .agents/skills)、Claude Code (.claude/skills)
# 不修改目標專案的 .gitignore，改寫入 .git/info/exclude 保持 git status 乾淨。

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CAPA_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOCAL_ENV="${CAPA_ROOT}/.local.env"

PRIVATE_REPO_DIR=""
KNOWLEDGE_DIR=""

if [[ -f "${LOCAL_ENV}" ]]; then
  # shellcheck disable=SC1090
  source "${LOCAL_ENV}"
fi

MARKER_START="# >>> CapaRepo managed links >>>"
MARKER_END="# <<< CapaRepo managed links <<<"

usage() {
  cat <<EOF
用法：
  $(basename "$0") link <專案路徑> [company]   掛載規則與 Skills（預設為一般專案，加 company 才額外掛載公司規則與 bmad 等技能）
  $(basename "$0") unlink <專案路徑>           移除本腳本建立的軟連結與 .git/info/exclude 紀錄
  $(basename "$0") status <專案路徑>           檢視該專案目前的掛載狀態

範例：
  $(basename "$0") link /path/to/personal-project
  $(basename "$0") link /path/to/company-project company
EOF
}

resolve_dir() {
  local target="$1"
  if [[ ! -d "${target}" ]]; then
    echo "錯誤：找不到目錄 ${target}" >&2
    exit 1
  fi
  (cd "${target}" && pwd)
}

remove_exclude_block() {
  local project_dir="$1"
  local exclude_file="${project_dir}/.git/info/exclude"
  if [[ -f "${exclude_file}" ]]; then
    local tmp_file
    tmp_file="$(mktemp)"
    awk -v start="${MARKER_START}" -v end="${MARKER_END}" '
      $0 == start { in_block = 1; next }
      $0 == end { in_block = 0; next }
      !in_block { print }
    ' "${exclude_file}" > "${tmp_file}"
    mv "${tmp_file}" "${exclude_file}"
  fi
}

write_exclude_block() {
  local project_dir="$1"
  shift
  local entries=("$@")
  local git_info_dir="${project_dir}/.git/info"
  local exclude_file="${git_info_dir}/exclude"

  if [[ ! -d "${project_dir}/.git" ]]; then
    echo "提示：${project_dir} 不是 Git 儲存庫，略過寫入 .git/info/exclude。"
    return 0
  fi

  mkdir -p "${git_info_dir}"
  touch "${exclude_file}"
  remove_exclude_block "${project_dir}"

  {
    echo ""
    echo "${MARKER_START}"
    for entry in "${entries[@]}"; do
      echo "${entry}"
    done
    echo "${MARKER_END}"
  } >> "${exclude_file}"
}

LINKED_SKILLS=()

link_skill_dir() {
  local src_parent="$1"
  local project_dir="$2"

  [[ -d "${src_parent}" ]] || return 0

  for skill_path in "${src_parent}"/*; do
    [[ -d "${skill_path}" ]] || continue
    [[ -f "${skill_path}/SKILL.md" ]] || continue

    local skill_name
    skill_name="$(basename "${skill_path}")"

    for tool_dir in ".agents/skills" ".claude/skills" ".gemini/skills"; do
      mkdir -p "${project_dir}/${tool_dir}"
      local dest="${project_dir}/${tool_dir}/${skill_name}"
      if [[ -e "${dest}" && ! -L "${dest}" ]]; then
        echo "略過（已存在實體目錄/檔案）：${dest}"
        continue
      fi
      ln -sfn "${skill_path}" "${dest}"
      LINKED_SKILLS+=("${tool_dir}/${skill_name}")
    done
  done
}

cmd_link() {
  local project_dir
  project_dir="$(resolve_dir "$1")"
  local profile="${2:-default}"

  if [[ "${profile}" != "default" && "${profile}" != "company" ]]; then
    echo "錯誤：不支援的 profile '${profile}'，僅接受 default 或 company。" >&2
    exit 1
  fi

  # 先清理舊的 CapaRepo 連結，避免切換 profile 後殘留
  cmd_unlink "${project_dir}" --quiet

  local exclude_entries=()
  local manifest_file="${project_dir}/.capa/linked-manifest.txt"

  mkdir -p "${project_dir}/.capa/rules"
  exclude_entries+=(".capa/")

  # 1. 連結通用規則
  ln -sfn "${CAPA_ROOT}/docs/rules/base.md" "${project_dir}/.capa/rules/base.md"
  ln -sfn "${CAPA_ROOT}/docs/coding-standards.md" "${project_dir}/.capa/rules/coding-standards.md"

  # 2. 若為 company profile 且有設定 Private Repo，連結公司補充規則
  if [[ "${profile}" == "company" && -n "${PRIVATE_REPO_DIR}" && -f "${PRIVATE_REPO_DIR}/private-config/rules/company.md" ]]; then
    ln -sfn "${PRIVATE_REPO_DIR}/private-config/rules/company.md" "${project_dir}/.capa/rules/company.md"
  fi

  # 3. 連結 Skills（default 一律掛載；company profile 才額外掛載 company/）
  LINKED_SKILLS=()
  link_skill_dir "${CAPA_ROOT}/skills/default" "${project_dir}"
  if [[ -n "${PRIVATE_REPO_DIR}" ]]; then
    link_skill_dir "${PRIVATE_REPO_DIR}/private-skills/default" "${project_dir}"
  fi

  if [[ "${profile}" == "company" ]]; then
    link_skill_dir "${CAPA_ROOT}/skills/company" "${project_dir}"
    if [[ -n "${PRIVATE_REPO_DIR}" ]]; then
      link_skill_dir "${PRIVATE_REPO_DIR}/private-skills/company" "${project_dir}"
    fi
  fi

  # 記錄清單供 unlink 使用
  {
    echo "profile=${profile}"
    if [[ ${#LINKED_SKILLS[@]} -gt 0 ]]; then
      for item in "${LINKED_SKILLS[@]}"; do
        echo "${item}"
      done
    fi
  } > "${manifest_file}"

  if [[ ${#LINKED_SKILLS[@]} -gt 0 ]]; then
    for item in "${LINKED_SKILLS[@]}"; do
      exclude_entries+=("${item}")
    done
  fi

  write_exclude_block "${project_dir}" "${exclude_entries[@]}"

  echo "✓ 已掛載 CapaRepo 至：${project_dir}（profile: ${profile}）"
  echo "  - 規則連結位置：${project_dir}/.capa/rules/"
  echo "  - 已寫入 .git/info/exclude（未改動 .gitignore）"

  if [[ -f "${project_dir}/AGENTS.md" || -f "${project_dir}/CLAUDE.md" ]]; then
    echo ""
    echo "ℹ 偵測到該專案已有 AGENTS.md 或 CLAUDE.md（未覆蓋原檔）。"
  else
    echo ""
    echo "ℹ 建議在該專案的 AGENTS.md（或 CLAUDE.md）開頭加上以下引入指示："
  fi
  echo "  請先閱讀 .capa/rules/base.md"
  if [[ "${profile}" == "company" && -L "${project_dir}/.capa/rules/company.md" ]]; then
    echo "  請先閱讀 .capa/rules/company.md"
  fi
}

cmd_unlink() {
  local project_dir
  project_dir="$(resolve_dir "$1")"
  local quiet="${2:-}"
  local manifest_file="${project_dir}/.capa/linked-manifest.txt"

  if [[ -f "${manifest_file}" ]]; then
    while IFS= read -r line; do
      [[ -z "${line}" || "${line}" == profile=* ]] && continue
      local target="${project_dir}/${line}"
      if [[ -L "${target}" ]]; then
        rm -f "${target}"
      fi
    done < "${manifest_file}"
  fi

  if [[ -d "${project_dir}/.capa" ]]; then
    rm -rf "${project_dir}/.capa"
  fi

  remove_exclude_block "${project_dir}"

  if [[ "${quiet}" != "--quiet" ]]; then
    echo "✓ 已從 ${project_dir} 移除 CapaRepo 掛載與 .git/info/exclude 紀錄。"
  fi
}

cmd_status() {
  local project_dir
  project_dir="$(resolve_dir "$1")"
  local manifest_file="${project_dir}/.capa/linked-manifest.txt"

  if [[ ! -f "${manifest_file}" ]]; then
    echo "未掛載：${project_dir}"
    return 0
  fi

  echo "已掛載專案：${project_dir}"
  grep '^profile=' "${manifest_file}" || true
  echo "規則連結："
  ls -la "${project_dir}/.capa/rules/" 2>/dev/null || true
  echo "Skills 連結："
  grep -v '^profile=' "${manifest_file}" || echo "（無）"
}

main() {
  local action="${1:-}"
  case "${action}" in
    link)
      [[ $# -ge 2 ]] || { usage; exit 1; }
      cmd_link "$2" "${3:-default}"
      ;;
    unlink)
      [[ $# -ge 2 ]] || { usage; exit 1; }
      cmd_unlink "$2"
      ;;
    status)
      [[ $# -ge 2 ]] || { usage; exit 1; }
      cmd_status "$2"
      ;;
    *)
      usage
      exit 1
      ;;
  esac
}

main "$@"

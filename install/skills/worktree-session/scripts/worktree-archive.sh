#!/usr/bin/env bash
# 归档一个 work 的会话层（SESSION*.md / notes/ / .agent-tmp 里的文本脚本），供删除 worktree 前保命。
# 只复制、只校验、从不删除任何东西 —— 删除由 /work-end 在用户批准后单独执行。
#
# 用法: worktree-archive.sh <worktree 绝对路径> [归档根目录] [--with-products]
#   默认归档根: ~/develop-archive（**必须不在 worktree.base 内**，否则会被 `omp worktree clear` 当 stray 删掉）
#   --with-products: 连大产物（二进制、输出）一起归档
#   默认: 脚本/配置/文本一定归档（含 out/ 下）；其他文件 ≤256KB 也归档；大产物跳过但列进清单
# 产物: <根>/<repo 简称>/<work 名>-<时间戳>/{SESSION.md,notes/,logs/,agent-tmp-text/,ARCHIVE.md}
set -uo pipefail

with_products=0
args=()
skipped_list=()
for a in "$@"; do
  case "$a" in
    --with-products) with_products=1 ;;
    *) args+=("$a") ;;
  esac
done
set -- "${args[@]:-}"

WT="${1:-}"
ROOT="${2:-$HOME/develop-archive}"
[ -n "$WT" ] || { sed -n '2,9p' "$0" >&2; exit 2; }
WT="$(readlink -f "$WT")"
[ -d "$WT" ] || { echo "not a directory: $WT" >&2; exit 1; }
is_work_root=0
if [ -f "$WT/work.json" ] || { [ -f "$WT/SESSION.md" ] && [ ! -e "$WT/.git" ]; }; then
  is_work_root=1
  helper="$(dirname "$(readlink -f "$0")")/worktree-work.py"
  [ -f "$helper" ] || { echo "missing worktree-work.py helper: $helper" >&2; exit 1; }
  if ! members_json="$(python3 "$helper" verify "$WT")"; then
    echo "work root validation failed: $WT" >&2
    exit 1
  fi
  if ! jq -e 'type == "object" and (.members | type == "array")' >/dev/null <<<"$members_json"; then
    echo "worktree-work.py verify returned invalid JSON entry" >&2
    exit 1
  fi
else
  [ -f "$WT/SESSION.md" ] || { echo "no SESSION.md at $WT — 不像 workflow worktree，拒绝归档" >&2; exit 1; }
fi

if [ "$is_work_root" -eq 1 ]; then
  name="$(basename "$WT")"
  repo_tag="$name"
  gitdir=""
else
  name="$(basename "$WT")"
  gitdir="$(git -C "$WT" rev-parse --git-common-dir 2>/dev/null || true)"
  repo_tag="$(basename "${gitdir%/.git}")"
  [ -n "$repo_tag" ] || repo_tag="$name"
fi
state="$(awk '
  /^[[:space:]]*-[[:space:]]*\*{0,2}状态\*{0,2}[:：]/ {
    line = $0; sub(/^[[:space:]]*-[[:space:]]*\*{0,2}状态\*{0,2}[:：][[:space:]]*/, "", line); print line; exit
  }
' "$WT/SESSION.md" 2>/dev/null | sed 's/<!--.*$//; s/[`*]//g' | sed 's/[[:space:]　]*$//' | awk '{$1=$1};1' | cut -d' ' -f1 | sed 's/[^a-z].*$//')"
state="${state:--}"

base="${OMP_WORKTREE_DIR:-}"
if [ -z "$base" ]; then
  base="$(omp config get worktree.base --json 2>/dev/null | jq -r '.value // empty')"
fi
base="$(readlink -f "${base:-$HOME/.omp/wt}" 2>/dev/null || echo "${base:-$HOME/.omp/wt}")"
root_real="$(readlink -f "$ROOT" 2>/dev/null || echo "$ROOT")"
case "$root_real/" in
  "$base/"|"$base"/*) printf '拒绝：归档根 %s 在 worktree.base（%s）内 —— 会被 `omp worktree clear` 当 stray 删掉。换位置。\n' "$root_real" "$base" >&2; exit 1 ;;
esac

stamp="$(date '+%Y%m%d-%H%M%S')"
DEST="$root_real/$repo_tag/$name-$stamp"
[ -e "$DEST" ] && { echo "目标已存在，拒绝覆盖: $DEST" >&2; exit 1; }

mkdir -p "$DEST/notes" "$DEST/logs" "$DEST/agent-tmp-text"

# Collect metadata first; every copy remains cmp-verified below.
sources=()
if [ "$is_work_root" -eq 1 ]; then
  [ ! -f "$WT/work.json" ] || sources+=("$WT/work.json")
  for f in "$WT"/SESSION.md "$WT"/SESSION-*.md; do [ -f "$f" ] && sources+=("$f"); done
  if [ -d "$WT/notes" ]; then while IFS= read -r -d '' f; do sources+=("$f"); done < <(find "$WT/notes" -type f -print0); fi
  if [ -d "$WT/scripts" ]; then while IFS= read -r -d '' f; do sources+=("$f"); done < <(find "$WT/scripts" -type f -print0); fi
else
  for f in "$WT"/SESSION.md "$WT"/SESSION-*.md; do [ -f "$f" ] && sources+=("$f"); done
  if [ -d "$WT/notes" ]; then for f in "$WT"/notes/*.md; do [ -f "$f" ] && sources+=("$f"); done; fi
fi

# 归档规则（`--with-products` 时全部归档，除 __pycache__）：
#   1) 文本/脚本/配置类扩展名 → **一律归档**（不管在 out/ 还是别处），单文件上限 2MB
#   2) 其他类型 ≤256KB → 也归档（小二进制、小输入数据往往是复现必需的）
#   3) 其余（大产物）→ 跳过，但**逐个列进 ARCHIVE.md 的「未归档」段**（路径 + 大小 + 原因），不静默丢
TEXT_EXT_RE='\.(sh|bash|zsh|py|ts|mjs|cjs|js|md|txt|log|json|jsonl|yml|yaml|toml|ini|cfg|conf|env|sql|csv|tsv|proto|go|rs|c|h|cc|cpp|hpp|java|rb|pl|php|xml|html|css|scss|diff|patch|tf|mk|cmake)$'
ARCHIVE_TEXT_MAX=$((2 * 1024 * 1024))
ARCHIVE_ANY_MAX=$((256 * 1024))

scan_fail=0
if [ -d "$WT/.agent-tmp" ]; then
  scan_tmp=$(mktemp "$DEST/.agent-scan.XXXXXX") || exit 1
  if find "$WT/.agent-tmp" -type f -not -path '*/__pycache__/*' -print0 > "$scan_tmp"; then
    while IFS= read -r -d '' f; do
      rel="${f#"$WT"/}"
      sz=$(stat -c %s "$f" 2>/dev/null || echo 0)
      if [ "$with_products" -eq 1 ]; then
        sources+=("$f"); continue
      fi
      if printf '%s' "$rel" | grep -qEi "$TEXT_EXT_RE" && [ "$sz" -le "$ARCHIVE_TEXT_MAX" ]; then
        sources+=("$f"); continue
      fi
      if [ "$sz" -le "$ARCHIVE_ANY_MAX" ]; then
        sources+=("$f"); continue
      fi
      skipped_list+=("$rel|$sz")
    done < "$scan_tmp"
  else
    echo "无法完整扫描 .agent-tmp，拒绝声明归档成功" >&2
    scan_fail=1
  fi
  rm -f "$scan_tmp"
fi

# Work 根下白名单之外的文件也归档或逐一登记，不能让根级产物静默消失。
if [ "$is_work_root" -eq 1 ]; then
  scan_tmp=$(mktemp "$DEST/.root-scan.XXXXXX") || exit 1
  if find "$WT" \( -path "$WT/repos" -o -path "$WT/.git" \) -prune -o \
      -type f -not -path '*/__pycache__/*' -print0 > "$scan_tmp"; then
    while IFS= read -r -d '' f; do
      rel="${f#"$WT"/}"
      case "$rel" in
        work.json|SESSION.md|SESSION-*.md|notes/*|scripts/*|.agent-tmp/*|repos/*) continue ;;
      esac
      sz=$(stat -c %s "$f" 2>/dev/null || echo 0)
      if [ "$with_products" -eq 1 ]; then
        sources+=("$f"); continue
      fi
      if printf '%s' "$rel" | grep -qEi "$TEXT_EXT_RE" && [ "$sz" -le "$ARCHIVE_TEXT_MAX" ]; then
        sources+=("$f"); continue
      fi
      if [ "$sz" -le "$ARCHIVE_ANY_MAX" ]; then
        sources+=("$f"); continue
      fi
      skipped_list+=("$rel|$sz")
    done < "$scan_tmp"
  else
    echo "无法完整扫描工作根，拒绝声明归档成功" >&2
    scan_fail=1
  fi
  rm -f "$scan_tmp"
fi

fail=$scan_fail; copied=0; skipped=0
manifest_files=()
for src in "${sources[@]:-}"; do
  [ -n "$src" ] || continue
  rel="${src#"$WT"/}"
  case "$rel" in
    notes/*) dst="$DEST/$rel" ;;
    SESSION-*.md) dst="$DEST/logs/$rel" ;;
    .agent-tmp/*) dst="$DEST/agent-tmp-text/${rel#.agent-tmp/}" ;;
    *) dst="$DEST/$rel" ;;
  esac
  mkdir -p "$(dirname "$dst")"
  if cp -p "$src" "$dst" && cmp -s "$src" "$dst"; then
    copied=$((copied+1)); manifest_files+=("$rel")
  else
    printf '拷贝或校验失败: %s\n' "$rel" >&2; fail=1; skipped=$((skipped+1))
  fi
done

manifest="$DEST/ARCHIVE.md"
if {
  echo "# 归档 — $name"
  echo
  echo "- 归档时间: $(date '+%F %T')"
  echo "- 原 worktree/work root: $WT"
  echo "- 归档根: $root_real（**不在 worktree.base 内**，不会被 omp worktree clear 删）"
  if [ "$is_work_root" -eq 1 ]; then
    if [ "$(jq '.members | length' <<<"$members_json")" -eq 0 ]; then
      echo "- 类型: Gitless work root（无 Git 成员；按 SESSION.md 验收标准完成）"
      echo "- 会话状态: \`$state\`"
    else
      echo "- 类型: 多仓库 work root（根目录本身不是 Git 仓库）"
      echo "- 校验: \`python3 worktree-work.py verify\` 成功"
    fi
    echo
    echo "## 成员仓库"
    echo "| 名称 | 路径 | Git common-dir | 分支 | HEAD | dirty | MR |"
    echo "|---|---|---|---|---|---:|---|"
    while IFS= read -r member; do
      m_name="$(jq -r '.name' <<<"$member")"
      m_path="$(jq -r '.path' <<<"$member")"
      m_repo="$(jq -r '.repo' <<<"$member")"
      m_branch="$(jq -r '.branch' <<<"$member")"
      m_head="$(jq -r '.head' <<<"$member")"
      m_mr="$(jq -r '.mr // "—"' <<<"$member")"
      if m_status="$(git -C "$m_path" status --porcelain 2>/dev/null)"; then
        if [ -n "$m_status" ]; then m_dirty=yes; else m_dirty=no; fi
      else
        echo "git status failed for member: $m_path" >&2
        m_dirty=unknown
        fail=1
      fi
      printf '| %s | `%s` | `%s` | `%s` | `%s` | %s | %s |\n' "$m_name" "$m_path" "$m_repo" "$m_branch" "$m_head" "$m_dirty" "$m_mr"
    done < <(jq -c '.members[]' <<<"$members_json")
    echo
    echo "> MR 状态按 manifest 原样记录；Git ancestry 不用于推断 MR 已合并。"
    echo "- 会话状态: \`$state\`"
  else
    echo "- 分支: $(git -C "$WT" rev-parse --abbrev-ref HEAD 2>/dev/null)"
    echo "- HEAD: $(git -C "$WT" rev-parse HEAD 2>/dev/null)"
    echo "- 归档时声明状态: \`$state\`"
    if [ "$state" = "active" ]; then
      echo "  ⚠️ 状态仍是 \`active\`（不是 paused/delivered/merged/abandoned）—— 确认这个 work 确实不在办再清理；"
      echo "     归档不会替你判断，worktree 删掉后只能从这里回读。"
    fi
  fi
  echo "- 拷贝即校验: 每个文件都用 cmp 与源比对，fail=$fail"
  echo
  echo "## 归档时的状态快照"
  echo '```'
  if [ "$is_work_root" -eq 1 ]; then
    while IFS= read -r member; do
      m_name="$(jq -r '.name' <<<"$member")"; m_path="$(jq -r '.path' <<<"$member")"
      echo "\$ git -C $m_path status --porcelain ($m_name)"
      git -C "$m_path" status --porcelain 2>/dev/null
      echo "\$ git -C $m_path log --oneline -8 ($m_name)"
      git -C "$m_path" log --oneline -8 2>/dev/null
    done < <(jq -c '.members[]' <<<"$members_json")
  else
    echo '$ git status --porcelain'; git -C "$WT" status --porcelain 2>/dev/null | head -40
    echo '$ git log --oneline -8'; git -C "$WT" log --oneline -8 2>/dev/null
  fi
  echo '```'
  echo "## 归档文件（sha256，供日后核对）"
  echo '```'
  if ! ( cd "$DEST" && find . -type f -not -name ARCHIVE.md -print0 | sort -z | xargs -0 sha256sum ); then
    echo "checksum generation failed" >&2
    fail=1
  fi
  echo '```'
  echo
  echo "## 未归档（默认跳过，可重跑归档加 --with-products 保留）"
  if [ "${#skipped_list[@]}" -eq 0 ]; then
    echo "（无）"
  else
    for item in "${skipped_list[@]}"; do
      printf -- '- `%s`（%s 字节）\n' "${item%%|*}" "${item##*|}"
    done
    echo
    echo "> 判定依据: 非脚本/配置类且体积超过阈值 → 视为可反复生成的产物。若其中有不便重跑的数据，"
    echo '> 请用 `--with-products` 重新归档，或先把它移出 worktree 再清理。'
  fi
  echo
  echo "## 恢复方法"
  echo "后续还要接着干这个 work → 在新 worktree 里把本目录的 SESSION.md/notes/ 拷回去；"
  echo '查询历史 → 直接读这里（`grep -r` 全归档可搜）。跨仓库可复用的结论应已在 /work-end 提升成 stele claim。'
} > "$manifest"; then
  :
else
  echo "manifest write failed: $manifest" >&2
  fail=1
fi
if [ ! -s "$manifest" ]; then
  echo "manifest missing or empty: $manifest" >&2
  fail=1
fi

echo "work:        $name"
echo "archived to: $DEST"
echo "files:       已归档并校验 $copied 个；大产物未归档 ${#skipped_list[@]} 个；拷贝失败 $skipped 个 | 清单 ARCHIVE.md"
echo "verify:      $([ "$fail" -eq 0 ] && echo OK || echo FAILED)"
[ "$fail" -eq 0 ] && [ -s "$manifest" ] || exit 1
echo
if [ "$is_work_root" -eq 1 ]; then
  echo "归档只复制并校验，不移动或删除任何成员仓库。"
else
  echo "校验通过后，才可以在用户批准下执行 git worktree remove（见 skill://worktree-session/references/end.md §4）。"
fi

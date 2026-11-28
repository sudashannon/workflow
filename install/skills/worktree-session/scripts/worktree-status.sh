#!/usr/bin/env bash
# Read-only inventory of agent-managed worktrees. No writes, no git mutations.
# Usage: worktree-status.sh [--sessions | --json | --all] [--fast] [--refresh]
#   --sessions  列工作根（新布局）及旧版平铺 worktree，人读表
#   --json      同范围机器可读（/work-list、/work-select）
#   --all       只读盘点 OMP 自用 worktree.base（不含 ~/develop 的持久 work）
#   --fast      改动计数只数 tracked；--refresh 忽略 TTL 缓存
#   工作根在 WORK_ROOT_BASE（默认 ~/develop）；OMP 自用 worktree.base 独立配置
#   缓存：--json 默认 60s（WT_STATUS_TTL 可调）
set -uo pipefail

all=0; sessions_mode=0; json_mode=0; fast_mode=0; refresh=0
while [ $# -gt 0 ]; do
  case "$1" in
    --all) all=1 ;;
    --sessions) sessions_mode=1 ;;
    --json) json_mode=1 ;;
    --fast) fast_mode=1 ;;
    --refresh) refresh=1 ;;
    -h|--help) sed -n '3,9p' "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
  shift
done

command -v jq >/dev/null || { echo "jq not found" >&2; exit 1; }

# 缓存命中时不启动 omp；显式工作根与配置变更分别进 key。
now=$(date +%s)
work_root_base="${WORK_ROOT_BASE:-$HOME/develop}"
cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/omp-worktree-session"
cache_key=$(printf '%s|%s' "$work_root_base" "$(stat -c '%y:%s' "$HOME/.omp/agent/config.yml" 2>/dev/null)" | md5sum | cut -c1-8)
cache_file="$cache_dir/list-$cache_key$([ "$fast_mode" -eq 1 ] && echo -fast).json"
ttl="${WT_STATUS_TTL:-60}"
if [ "$json_mode" -eq 1 ] && [ "$refresh" -eq 0 ] && [ -s "$cache_file" ]; then
  age=$(( now - $(stat -c %Y "$cache_file" 2>/dev/null || echo 0) ))
  if [ "$age" -ge 0 ] && [ "$age" -lt "$ttl" ]; then cat "$cache_file"; exit 0; fi
fi

# 改动计数：默认含未跟踪文件；--fast 跳过未跟踪扫描（大仓实测 2.1s -> 0.15s）
dirty_flags=(--porcelain --ignore-submodules=all)
[ "$fast_mode" -eq 1 ] && dirty_flags+=(--untracked-files=no)
WT_DIRTY_FLAGS="${dirty_flags[*]}"

# 持久旧版 worktree 仍从 ~/develop 枚举；新式 work 根由 worktree-work.py 自行扫描。
# --all/default 继续盘点 OMP 自用 base，不把持久 work 当清理候选。
base="${OMP_WORKTREE_DIR:-}"
[ -z "$base" ] && base=$(omp config get worktree.base --json 2>/dev/null | jq -r '.value // empty')
[ -z "$base" ] && base="$HOME/.omp/wt"
base="${base/#\~/$HOME}"
if [ "$json_mode" -eq 1 ] || [ "$sessions_mode" -eq 1 ]; then
  json=$(OMP_WORKTREE_DIR="$work_root_base" omp worktree list --json) || exit 1
else
  json=$(omp worktree list --json) || exit 1
fi
total=$(jq 'length' <<<"$json")

field() {  # $1=file $2=label -> 取含该 label 的 bullet 及其缩进续行并拼成一行（label 可被 ** 包裹）
  awk -v lbl="$2" '
    index($0, lbl) > 0 && !grab {
      grab = 1; sub("^.*" lbl "[[:space:]]*", ""); printf "%s", $0; next
    }
    grab && /^[[:space:]]+[^[:space:]]/ {
      sub("^[[:space:]]+", ""); printf " %s", $0; next
    }
    grab { exit }
    END { printf "\n" }
  ' "$1"
}

next_for() {  # $1=state $2=dirty $3=idle $4=mergeState $5=name
  # 未提交源码不在会话层归档内；清理建议必须先处理它。
  if [ "$2" -gt 0 ] && { [ "$1" = merged ] || [ "$1" = abandoned ] || [ "$4" = merged ]; }; then
    echo "本地有 $2 处未提交改动：先核对归属并保存（提交/备份需批准），确认 MR 状态后才能归档清理"
    return
  fi
  case "$1" in
    -|"") echo "补状态行（模板见 skill://worktree-session）→ 再核对 /work-review $5" ;;
    active)
      if [ "$4" = merged ]; then echo "本地基线包含 HEAD：先核对 MR 确已合入，再考虑 /work-end merge"
      elif [ "$3" -gt 14 ]; then echo "IDLE ${3} 天：核对继续、暂停或收尾的意图"
      elif [ "$2" -gt 0 ]; then echo "继续推进；本地有 $2 处未提交改动"
      else echo "继续推进 /work-continue"
      fi ;;
    paused) echo "需要恢复时执行 /work-continue $5" ;;
    delivered)
      if [ "$2" -gt 0 ]; then echo "本地有 $2 处未提交改动：先核对当前工作、CI 与讨论，不能只等 MR 合入"
      elif [ "$4" = merged ]; then echo "本地基线包含 HEAD：核对 MR 确已合入后再 /work-end merge"
      elif [ "$4" = no-commits ]; then echo "无新提交却标 delivered：核对 SESSION.md 与 MR 状态"
      else echo "核对 MR 的 CI 与讨论；确已合入后再 /work-end merge"
      fi ;;
    merged) echo "核对 MR 已合入及工作树干净，再归档并校验后清理（需批准）" ;;
    abandoned) echo "核对未提交改动与备份，再归档并校验后清理（需批准）" ;;
    archived) echo "已在 ~/develop-archive 归档，无待办" ;;
    *) echo "状态值 '$1' 不在枚举内：核对 SESSION.md 的状态行" ;;
  esac
}

collect() {  # TSV: name path parentRepo branch kind idleDays goal current dirty logs notes state mergeState next hasSession
  local -A seen_real=() primary=() dirty_map=()
  local -a scan_path=() scan_branch=() scan_kind=() scan_parent=()
  local -a cand_path=() cand_branch=() cand_kind=() cand_parent=() cand_session=()
  # 先保留每条真实路径：一个有 SESSION.md 的主目录可以带上同分支、同父仓库的兄弟目录。
  # symlink 别名排在实体目录之后，以 realpath 去重但保留可用的 /move 路径。
  while IFS=$'\t' read -r path branch kind parent; do
    [ -n "$path" ] && [ -d "$path" ] || continue
    # work.json 所在根目录不是 Git 工作树，交给新布局的扫描器处理。
    [ -e "$path/.git" ] || continue
    real=$(readlink -f "$path" 2>/dev/null || echo "$path")
    [ -n "${seen_real[$real]:-}" ] && continue
    seen_real[$real]=1
    scan_path+=("$path"); scan_branch+=("$branch"); scan_kind+=("$kind"); scan_parent+=("$parent")
    if [ -f "$path/SESSION.md" ] && [ "$branch" != "-" ] && [ -n "$parent" ]; then
      primary["$branch@$parent"]=1
    fi
  done < <(jq -r '.[] | [.path, (.branch // "-"), (.kind // "?"), (.parentRepo // "")] | @tsv' <<<"$json" \
           | while IFS=$'\t' read -r p b k pa; do
               if [ -L "$p" ]; then printf '1\t%s\t%s\t%s\t%s\n' "$p" "$b" "$k" "$pa"
               else printf '0\t%s\t%s\t%s\t%s\n' "$p" "$b" "$k" "$pa"; fi
             done | sort -s -k1,1 | cut -f2-)
  local i
  for i in "${!scan_path[@]}"; do
    path="${scan_path[$i]}"; branch="${scan_branch[$i]}"; parent="${scan_parent[$i]}"
    if [ -f "$path/SESSION.md" ]; then has_session=1
    elif [ "$branch" != "-" ] && [ -n "$parent" ] && [ -n "${primary["$branch@$parent"]:-}" ]; then has_session=0
    else continue
    fi
    cand_path+=("$path"); cand_branch+=("$branch"); cand_kind+=("${scan_kind[$i]}")
    cand_parent+=("$parent"); cand_session+=("$has_session")
  done

  # 第二遍：并行算改动数 + 是否已合入 —— 单个 `git status` 在大仓（rx101 .repo，6 万+ 文件）可达 2-9s，
  # 串行累加就是十几秒；并行后总耗时 ≈ 最慢的那一个。--fast 时跳过未跟踪扫描（实测 2.1s -> 0.15s）。
  # merged 用 SESSION.md 里登记的分支基线 ref 判定：HEAD 是基线的祖先 = 已合入（不能用
  # `branch -r --contains`，那会把 work 自己推送的 feature 分支也算命中，永远"已合入"）。
  if [ "${#cand_path[@]}" -gt 0 ]; then
    local dirty_tmp; dirty_tmp=$(mktemp)
    export WT_DIRTY_FLAGS
    printf '%s\n' "${cand_path[@]}" | xargs -r -P 8 -I{} bash -c '
      read -r -a f <<< "$WT_DIRTY_FLAGS"
      n=$(git -C "$1" status "${f[@]}" 2>/dev/null | wc -l | tr -d " ")
      # 本地 Git 历史只是合入线索；真正清理前仍需核对 MR 状态。
      # 只从 SESSION.md 明确的「基线/共同祖先 ref @ 快照」段读取，绝不猜本分支或 SHA。
      ms="unknown"
      if [ -f "$1/SESSION.md" ]; then
        line=$(command grep -m1 -E "^[[:space:]]*-[[:space:]]*\*{0,2}分支\*{0,2}[:：]" "$1/SESSION.md" 2>/dev/null)
        tail="${line#*基线}"
        [ "$tail" != "$line" ] || tail="${line#*共同祖先}"
        if [ "$tail" != "$line" ]; then
          read -r base rec _ <<< "$(printf "%s" "$tail" | LC_ALL=C tr -c "A-Za-z0-9_./-" " ")"
          br=$(git -C "$1" symbolic-ref --quiet --short HEAD 2>/dev/null)
          case "$base" in "$br"|*/"$br") base="" ;; esac
          if [ -n "$base" ] && [[ "$rec" =~ ^[0-9a-fA-F]{7,40}$ ]] &&
             git -C "$1" rev-parse --verify --quiet "${base}^{commit}" >/dev/null 2>&1 &&
             git -C "$1" merge-base --is-ancestor "$rec" HEAD 2>/dev/null; then
            ahead=$(git -C "$1" rev-list --count "${base}..HEAD" 2>/dev/null)
            head=$(git -C "$1" rev-parse HEAD 2>/dev/null)
            if [[ "$ahead" =~ ^[0-9]+$ ]]; then
              if [ "$ahead" -gt 0 ]; then ms="not-merged"
              elif [[ "$head" == "$rec"* ]]; then ms="no-commits"
              else ms="merged"
              fi
            fi
          fi
        fi
      fi
      printf "%s\t%s\t%s\n" "$1" "${n:-0}" "$ms"
    ' _ {} > "$dirty_tmp"
    while IFS=$'\t' read -r p d m; do dirty_map["$p"]="${d:-0}|${m:--}"; done < "$dirty_tmp"
    rm -f "$dirty_tmp"
  fi

  # 第三遍：组装
  local i path
  for i in "${!cand_path[@]}"; do
    path="${cand_path[$i]}"
    sfiles=(); nfiles=(); sidle="-"; state="-"; goal=""; current=""; next=""
    if [ "${cand_session[$i]}" -eq 1 ]; then
      mapfile -t sfiles < <(command ls -1 "$path" 2>/dev/null | grep -E '^SESSION-.*\.md$' | sort)
      mapfile -t nfiles < <(command ls -1 "$path/notes" 2>/dev/null | grep -E '\.md$' | sort)
      sidle=$(( (now - $(stat -c %Y "$path/SESSION.md" 2>/dev/null || echo "$now")) / 86400 ))
      # 状态值只读首个英文单词；中文括号及行内注解不是状态的一部分。
      state=$(awk '
        /^[[:space:]]*-[[:space:]]*\*{0,2}状态\*{0,2}[:：]/ {
          line = $0; sub(/^[[:space:]]*-[[:space:]]*\*{0,2}状态\*{0,2}[:：][[:space:]]*/, "", line); print line; exit
        }
      ' "$path/SESSION.md" 2>/dev/null | sed 's/<!--.*$//; s/[`*]//g' | sed 's/[[:space:]　]*$//' | awk '{$1=$1};1' | cut -d' ' -f1 | sed 's/[^a-z].*$//')
      state="${state:--}"
      goal=$(field "$path/SESSION.md" '目标:')
      current=$(field "$path/SESSION.md" '当前:')
    fi
    dm="${dirty_map[$path]:-0|unknown}"
    d_only="${dm%%|*}"; m_only="${dm##*|}"
    if [ "${cand_session[$i]}" -eq 1 ]; then
      next=$(next_for "$state" "$d_only" "$sidle" "$m_only" "$(basename "$path")")
    fi
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
      "$(basename "$path")" "$path" "${cand_parent[$i]:-}" "${cand_branch[$i]:--}" "${cand_kind[$i]}" "$sidle" \
      "$goal" "$current" "$d_only" "$(IFS=,; echo "${sfiles[*]:-}")" "$(IFS=,; echo "${nfiles[*]:-}")" "$state" \
      "$m_only" "$next" "${cand_session[$i]}"
  done
}

# 一个 work = 一个分支（+同一父仓库）；.repo 多仓库检出会在同一分支下出现多个 worktree，
# 它们是同一个 work 的不同目录，合并成一行（paths 列保留全部路径）。detached 条目按路径各自成组。
GROUP_JQ='
  def grouped:
    map(. + {key: (if .branch == "-" or .branch == "" or .parentRepo == ""
                    then .path else (.branch + "@" + .parentRepo) end)})
    | group_by(.key)
    | map(
        ([.[] | select(.hasSession == "1")] | first) as $owner
        | ([.[] | .path] | sort_by(length)) as $paths
        | ([.[] | (.dirty | tonumber)] | add // 0) as $dirty
        # 缺 SESSION.md 的兄弟仓库没有可核验的基线，unknown 不能算 merged。
        | (if all(.[]; .mergeState == "merged") then "merged"
           elif any(.[]; .mergeState == "not-merged") then "not-merged"
           elif length == 1 and .[0].mergeState == "no-commits" then "no-commits"
           else "unknown" end) as $merge
        | {
            name: ($owner.path | split("/") | last),
            paths: $paths,
            branch: $owner.branch,
            kind: $owner.kind,
            worktrees: length,
            idleDays: ($owner.idle | tonumber?),
            goal: $owner.goal,
            current: $owner.current,
            dirty: $dirty,
            sessions: ($owner.sessions | split(",") | map(select(. != ""))),
            notes: ($owner.notes | split(",") | map(select(. != ""))),
            state: $owner.state,
            mergeState: $merge,
            merged: ($merge == "merged"),
            pathStatus: [.[] | {path, dirty: (.dirty | tonumber), mergeState}],
            next: (if $dirty > 0 and ($owner.state == "delivered" or $owner.state == "merged" or
                                     $owner.state == "abandoned" or $merge == "merged") then
                     "本地合计 \($dirty) 处未提交改动：先逐目录核对归属并保存，再确认 MR 状态"
                   elif length > 1 then
                     "同分支多目录：逐目录核对改动与基线，再确认 MR 状态"
                   else $owner.next end)
          }
      )
    | sort_by(.name);
'

legacy_json() {
  collect | jq -Rn "$GROUP_JQ"'[inputs | split("\t") | {
    name: .[0], path: .[1], parentRepo: .[2], branch: .[3], kind: .[4],
    idle: .[5], goal: .[6], current: .[7], dirty: .[8], sessions: .[9], notes: .[10], state: .[11],
    mergeState: .[12], next: .[13], hasSession: .[14]
  }] | grouped'
}

inventory_json() {
  local old new
  old=$(legacy_json) || return 1
  local flags=()
  [ "$fast_mode" -eq 1 ] && flags+=(--fast)
  new=$(python3 "$(dirname "$0")/worktree-work.py" list --root "$work_root_base" "${flags[@]}") || return 1
  jq -n --argjson old "$old" --argjson new "$new" '$old + $new | sort_by(.name)'
}

if [ "$json_mode" -eq 1 ]; then
  out=$(inventory_json) || exit 1
  if mkdir -p "$cache_dir" 2>/dev/null; then
    printf '%s\n' "$out" > "$cache_file.tmp.$$" 2>/dev/null && mv -f "$cache_file.tmp.$$" "$cache_file" 2>/dev/null
  fi
  printf '%s\n' "$out"
  exit 0
fi

if [ "$sessions_mode" -eq 1 ]; then
  out=$(inventory_json) || exit 1
  printf '%-38s %-32s %-9s %5s %5s %5s %4s %5s %s\n' NAME BRANCH STATE IDLE DIRTY WTS LOGS NOTES '目标 ｜ 当前 ｜ 下一步'
  jq -r '.[] | [.name, .branch, .state, (.idleDays // "-"), .dirty, .worktrees,
    (.sessions|length), (.notes|length), .goal, .current, .next, .kind]
    | map(tostring) | join("\u001f")' <<<"$out" |
  while IFS=$'\x1f' read -r name branch state idle dirty wts logs notes goal cur next kind; do
    cell_dirty="$dirty"
    case "$kind" in
      gitless) cell_dirty="-"; cell_wts=0 ;;
      invalid) cell_dirty="?"; cell_wts="?" ;;
      *) cell_wts="$([ "$wts" -gt 1 ] && echo "×$wts" || echo "1")" ;;
    esac
    printf '%-38s %-32s %-9s %5s %5s %5s %4s %5s %s\n' "$name" "$branch" "$state" \
      "$([ "$idle" = "-" ] && echo "-" || echo "${idle}d")" \
      "$cell_dirty" "$cell_wts" "$logs" "$notes" \
      "${goal:-（未填目标）}${cur:+ ｜ 当前: $cur}${next:+ ｜ 下一步: $next}"
  done
  printf '\n%s 个 work（新式 work 根 + 旧式平铺 worktree）｜ 范围：%s\n' "$(jq 'length' <<<"$out")" "$work_root_base"
  exit 0
fi

attn=0; sess=0; nosess=0
printf 'base: %s\nentries: %s\n\n' "$base" "$total"
printf '%-42s %-12s %-40s %6s %6s %s\n' NAME KIND BRANCH DIRTY IDLE FLAGS

while IFS=$'\t' read -r path kind branch parent; do
  [ -n "$path" ] || continue
  name=$(basename "$path")
  if [ ! -d "$path" ]; then
    printf '%-42s %-12s %-40s %6s %6s %s\n' "$name" "$kind" "-" "-" "-" "MISSING-DIR"
    attn=$((attn+1)); continue
  fi
  if [ "$fast_mode" -eq 1 ]; then
    dirty=$(git -C "$path" status --porcelain --untracked-files=no 2>/dev/null | wc -l | tr -d ' ')
  else
    dirty=$(git -C "$path" status --porcelain 2>/dev/null | wc -l | tr -d ' ')
  fi
  ctime=$(git -C "$path" log -1 --format=%ct 2>/dev/null)
  head8=$(git -C "$path" rev-parse --short=8 HEAD 2>/dev/null)

  # idle age: SESSION.md mtime when present, else last commit
  ref_time="$ctime"
  has_session=0
  if [ -f "$path/SESSION.md" ]; then
    has_session=1; sess=$((sess+1))
    ref_time=$(stat -c %Y "$path/SESSION.md" 2>/dev/null || echo "$ctime")
  else
    nosess=$((nosess+1))
  fi
  idle="-"
  if [ -n "$ref_time" ]; then idle="$(( (now - ref_time) / 86400 ))d"; fi

  flags=""
  if [ "$has_session" -eq 1 ]; then
    if [ -n "$ctime" ] && [ -n "$ref_time" ] && [ "$ref_time" -lt "$ctime" ]; then
      flags="$flags SESSION-STALE"
    fi
  fi
  [ -n "$dirty" ] && [ "$dirty" -gt 0 ] 2>/dev/null && flags="$flags DIRTY($dirty)"
  [ "$kind" = "pr-checkout" ] || flags="$flags KIND=$kind"
  [ -n "$head8" ] || flags="$flags NO-GIT"
  case "$branch" in ""|"-"|"HEAD") [ "${dirty:-0}" -gt 0 ] 2>/dev/null && flags="$flags DETACHED+DIRTY" ;; esac
  # NO-SESSION is normal on a cold start: only meaningful together with other signals
  [ "$has_session" -eq 0 ] && flags="$flags no-session"

  if [ -n "$flags" ] && [ "${flags// no-session/}" != "" ]; then
    attn=$((attn+1))
    printf '%-42s %-12s %-40s %6s %6s %s\n' \
      "$name" "$kind" "${branch:-$head8}" "$dirty" "$idle" "${flags# }"
  elif [ "$all" -eq 1 ]; then
    printf '%-42s %-12s %-40s %6s %6s %s\n' \
      "$name" "$kind" "${branch:-$head8}" "$dirty" "$idle" "${flags# }"
  fi
done < <(jq -r '.[] | [.path, (.kind // "?"), (.branch // "-"), (.parentRepo // "-")] | @tsv' <<<"$json")

printf '\n== %d need attention / %d total | with SESSION.md: %d | without: %d ==\n' \
  "$attn" "$total" "$sess" "$nosess"
echo "FLAGS: MISSING-DIR 目录不存在(可 prune) | SESSION-STALE SESSION.md 早于 HEAD 提交 | DIRTY(n) 未提交 |"
echo "       KIND!=pr-checkout 分类器认不出(omp worktree clear 会删) | NO-GIT 非 git 目录 | DETACHED+DIRTY 无分支且有改动 |"
echo "       no-session 尚未建工作台(冷启动常态，单独出现不算需关注)"
echo "IDLE = SESSION.md(或末次提交)距今天数。工作区别名/在飞任务需由 /work-review 用 parentRepo 与 SESSION.md 补齐。"

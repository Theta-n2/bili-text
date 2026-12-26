#!/usr/bin/env bash
# 将 bili-text 项目目录加入 bash 的 PATH（写入 ~/.bashrc 的受管区块，可重复执行）。
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "$(readlink -f -- "$0")")" && pwd)"
project_root="$(cd -- "$script_dir/.." && pwd)"
target="${1:-$project_root}"

if [ ! -d "$target" ]; then
  printf '错误：目录不存在：%s\n' "$target" >&2
  exit 1
fi
target="$(cd -- "$target" && pwd -P)"
if [ ! -x "$target/bili-text" ]; then
  printf '错误：%s 下没有可执行的 bili-text 入口脚本。\n' "$target" >&2
  exit 1
fi

rc_file="${BILI_TEXT_RC_FILE:-$HOME/.bashrc}"
begin="# >>> bili-text PATH >>>"
end="# <<< bili-text PATH <<<"
target_q="$(printf '%q' "$target")"

block="$(cat <<EOF
$begin
_bili_text_add_path() {
  case "\$PATH" in
    *":\$1:"*) ;;
    *) PATH="\$1:\$PATH"; export PATH ;;
  esac
}
_bili_text_add_path $target_q
unset -f _bili_text_add_path
$end
EOF
)"

mkdir -p -- "$(dirname -- "$rc_file")"
if [ ! -e "$rc_file" ]; then
  : > "$rc_file"
fi

start_count="$(grep -Fxc -- "$begin" "$rc_file" || true)"
end_count="$(grep -Fxc -- "$end" "$rc_file" || true)"
if [ "$start_count" -ne "$end_count" ] || [ "$start_count" -gt 1 ]; then
  printf '错误：%s 中的 bili-text 区块标记不完整或重复，请手动检查。\n' "$rc_file" >&2
  exit 1
fi

tmp="$(mktemp "${rc_file}.tmp.XXXXXX")"
trap 'rm -f -- "$tmp"' EXIT
awk -v begin="$begin" -v end="$end" '
  $0 == begin { skip = 1; next }
  $0 == end { skip = 0; next }
  skip { next }
  /^[[:space:]]*$/ { blank[++n] = $0; next }
  { for (i = 1; i <= n; i++) print blank[i]; n = 0; print }
' "$rc_file" > "$tmp"
printf '\n%s\n' "$block" >> "$tmp"
chmod --reference="$rc_file" "$tmp" 2>/dev/null || true
mv -f -- "$tmp" "$rc_file"
trap - EXIT

printf '已加入 PATH：%s\n写入文件：%s\n执行 `source %s` 或新开终端后生效。\n' \
  "$target" "$rc_file" "$rc_file"

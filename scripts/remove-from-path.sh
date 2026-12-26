#!/usr/bin/env bash
# 从 ~/.bashrc 的受管区块中移除 bili-text 项目目录；可重复执行。
set -euo pipefail

rc_file="${BILI_TEXT_RC_FILE:-$HOME/.bashrc}"
begin="# >>> bili-text PATH >>>"
end="# <<< bili-text PATH <<<"

if [ ! -f "$rc_file" ]; then
  printf '未找到 %s，无需移除。\n' "$rc_file"
  exit 0
fi

start_count="$(grep -Fxc -- "$begin" "$rc_file" || true)"
end_count="$(grep -Fxc -- "$end" "$rc_file" || true)"
if [ "$start_count" -eq 0 ] && [ "$end_count" -eq 0 ]; then
  printf '%s 中没有 bili-text 的 PATH 区块，无需移除。\n' "$rc_file"
  exit 0
fi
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
chmod --reference="$rc_file" "$tmp" 2>/dev/null || true
mv -f -- "$tmp" "$rc_file"
trap - EXIT

printf '已移除 %s 中的 bili-text PATH 区块；新开终端后生效（当前终端的 PATH 不变）。\n' "$rc_file"

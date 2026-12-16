#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../android-handoff"
tmp=$(mktemp -d)
trap 'rm -f -- "$tmp/compact" "$tmp/word"; rmdir -- "$tmp"' EXIT
python3 -B test-init.py
flags=(-std=c11 -Wall -Wextra -Werror -O2)
cc "${flags[@]}" test-compact.c -o "$tmp/compact"
"$tmp/compact"
cc "${flags[@]}" test-word.c -l:liblz4.so.1 -o "$tmp/word"
"$tmp/word"

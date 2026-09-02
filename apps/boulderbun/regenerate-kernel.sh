#!/bin/zsh
set -euo pipefail

app_root="${0:A:h}"
repo_root="${app_root:h:h}"
cd "$repo_root"

"$repo_root/fbu" emit-c \
  --symbol boulderbun_fbu_checked_sum \
  "$repo_root/examples/checked_sum.fbu" \
  "$app_root/Sources/FemtobunKernel/kernel.c"

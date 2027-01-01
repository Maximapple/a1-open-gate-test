#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the A1 open gate test kit, https://github.com/ArcaneLantern/a1-open-gate-test; terms and credits in NOTICE.
# Build the RAM-only Super 35 3:2 Open Gate v3 (Z5/Z6), bottom-band test5 v3 (Y5/Y6), and A-only test7 v1 (X16/X17) write libraries from unmodified readcheck.c.
set -euo pipefail
FW_DIR="${1:-${A1_FW_DIR:-${FW_ROOT:-}}}"
if [ -z "$FW_DIR" ]; then
  echo "Usage: $0 /path/to/a1_400_extracted (or set A1_FW_DIR or FW_ROOT)" >&2
  exit 2
fi
H="$(cd "$(dirname "$0")" && pwd)"
PY="${AL_ZIG_PYTHON:-python3}"
SEN="$(find -L "$FW_DIR" -name libsencore.so | grep -m1 'a1_400' || find -L "$FW_DIR" -name libsencore.so | head -n1)"
if [ -z "$SEN" ] || [ ! -f "$SEN" ]; then
  echo "libsencore.so not found under $FW_DIR" >&2
  exit 1
fi
for HDR in expected_sites_s35ogh2880_a1_v3.h expected_sites_s35t5_a1_v3.h expected_words_s35t7_a1_v1.h; do
  if [ ! -f "$H/../helper/$HDR" ]; then
    echo "Missing $HDR; run modding/a1/build_s35_og_a1.py first" >&2
    exit 1
  fi
done
cd "$H/../helper"
CC=("$PY" -m ziglang cc -target aarch64-linux-gnu -std=gnu11 -O1 -Wall -Wextra -Werror -fPIC -shared -nostdlib -ffreestanding
    -fno-stack-protector -fno-builtin -fno-asynchronous-unwind-tables -Wl,-soname,libJit.so -Wl,--no-undefined -Wl,-z,now -g0 -s -Wl,-z,max-page-size=4096)
SENSOR=(-DDESIGN_LABEL=SITES_DESIGN -DIMAGER=0x13399e0UL -DCTRL_DRVPARAM=0x684U -DREC=0x15cU)
"${CC[@]}" -DLEVEL=5 '-DSITES_H="expected_sites_s35ogh2880_a1_v3.h"' "${SENSOR[@]}" readcheck.c "$SEN" -o "$H/libJit_a1_Z5.so"
"${CC[@]}" -DLEVEL=6 '-DSITES_H="expected_sites_s35ogh2880_a1_v3.h"' "${SENSOR[@]}" readcheck.c "$SEN" -o "$H/libJit_a1_Z6.so"
"${CC[@]}" -DLEVEL=5 '-DSITES_H="expected_sites_s35t5_a1_v3.h"' "${SENSOR[@]}" readcheck.c "$SEN" -o "$H/libJit_a1_Y5.so"
"${CC[@]}" -DLEVEL=6 '-DSITES_H="expected_sites_s35t5_a1_v3.h"' "${SENSOR[@]}" readcheck.c "$SEN" -o "$H/libJit_a1_Y6.so"
"${CC[@]}" -DLEVEL=16 '-DWORDS_H="expected_words_s35t7_a1_v1.h"' readcheck.c "$SEN" -o "$H/libJit_a1_X16.so"
"${CC[@]}" -DLEVEL=17 '-DWORDS_H="expected_words_s35t7_a1_v1.h"' readcheck.c "$SEN" -o "$H/libJit_a1_X17.so"
cd "$H"
for N in Z5 Z6 Y5 Y6 X16 X17; do
  echo "$(shasum -a 256 "libJit_a1_$N.so" | cut -d' ' -f1) $(wc -c < "libJit_a1_$N.so" | tr -d ' ') $N"
done

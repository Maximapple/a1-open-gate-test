#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 gsaintmartin (contributor; see NOTICE)
# Part of the A1 open gate test kit, https://github.com/ArcaneLantern/a1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
VERSION="0.15"
export KIT_LAUNCHER="A1 S35 test5 bottom band" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "A1 S35 test5 bottom band - kit $VERSION"
echo "==== A1 S35 test5 bottom band, kit $VERSION ===="
echo "A1 open gate test kit $VERSION (build 86802298653fafd3e43fc7a90bc9437a) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
# A1 (firmware 4.00): S35 TEST 5 diagnostic v3 (s35t5_a1_v3 / Y5; cold boot, tripod, APS-C S35 Shooting ON, SteadyShot OFF, AVOID 59.94p/50p): 3840-row S35 readout with stock 5784x3264 -> 4336x2438 -> 3840x2160 stage shifted +600 rows down (lead=8, by=956, A=1037, B=969, stock AF 1399, ZafSgcTable +0xb4=4344, hw[0x1454]>>16 kept at stock 479, stock 1/1). OFFLINE-EMULATED ONLY - HAS NOT RUN ON A CAMERA YET. Ends with the read-only Movie check.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; a sleep or the power switch undoes only a part of it (seen on an A1 II).
# Extra options are passed on, e.g.  --dry-run
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply test5 --s35 "$@"

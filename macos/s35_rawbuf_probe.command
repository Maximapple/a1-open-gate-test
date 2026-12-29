#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the A1 open gate test kit, https://github.com/ArcaneLantern/a1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
VERSION="0.14"
export KIT_LAUNCHER="A1 S35 rawbuf probe" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "A1 S35 rawbuf probe - kit $VERSION"
echo "==== A1 S35 rawbuf probe (read-only), kit $VERSION ===="
echo "A1 open gate test kit $VERSION - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: using a camera tool is at your own risk."
# A1 (firmware 4.00): read-only probe for Super 35 4K raw buffer & slot state (issue #5).
# READ-ONLY: nothing in the camera's memory or settings is changed. Extra options are passed on, e.g.  --dry-run  --selftest
cd "$(dirname "$0")" || exit 1
case " $* " in
  *" --dry-run "*|*" --selftest "*) exec "$PWD/run.sh" run s35probe "$@" ;;
esac
read -r -p "Firmware version shown in the camera's menu (Setup, Version), e.g. 4.00: " FWV
echo "The results go to windows/camera_private (newest folder). Copy a1_report.txt or zip that folder."
exec "$PWD/run.sh" run s35probe --go --firmware-shown "$FWV" "$@"

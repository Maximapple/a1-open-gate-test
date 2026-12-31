<!-- SPDX-License-Identifier: GPL-3.0-only -->
<!-- Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern> -->
<!-- Copyright (C) 2026 Maximapple (contributor; see NOTICE) -->
<!-- Based on Arcane Lantern's A1 open gate test kit (https://github.com/ArcaneLantern); terms and credits in NOTICE. -->

# A1 (ILCE-1 4.00) Super 35 Open Gate Prototype (`s35ogh2880_a1_v2` & `s35t5_a1_v1`)

> **STATUS: `OFFLINE-EMULATED ONLY — not yet tested on physical hardware`.**
> Rebased onto **Kit 0.15** (`ff7479c`). Two minimal, **RAM-only** sensor-side steps for issue `#5` of `ArcaneLantern/a1-open-gate-test`. Neither touches flash storage, boot configuration, or any full-frame open-gate `.so` / design JSON / pinned SHA-256. A cold boot (battery out for 10 seconds) restores stock completely.

## Attribution & License

Based on **Arcane Lantern's A1 open gate test kit** (<https://github.com/ArcaneLantern>), licensed under `GPL-3.0-only` with the section 7 terms in [NOTICE](NOTICE). Built on the existing `readcheck.c` write helper (`LEVEL=5/6`, `MULTI_REC=1`).

## What Changed From `s35ogh2880_a1_v1`

1. **Stock AF & stock `lead=8` restored** — matches Sony's stock S35 AF layouts `0xc220c4` / `0xc22334` (`+0x06=41, +0x34=13, +0xa4=447, +0xc8=121, +0xca=479`, `LC[6]=1399`, `CROP[9]=13`, `P=447`), fixing the `1399` vs `1111` mismatch identified in review.
2. **Stored-record vertical sampling fixed in `s35ogh2880_a1_v2` (`+6/+7 = 1b 20` = `27/32`)** — confirmed in `0xa2795e` (`emu_fit_rows_a1.py`) that `v1`'s stock `1/1, 1/1` ratio would have cropped to `4320x2430` (`3240/3840` rows, `1.1852x` too tall). With `27/32`, `0xa2795e` takes all `4320x2880` (`3840/3840` rows, `1.0000x`).
3. **PAL apply-on-Movie rule** — because `0x348c24` recomputes stored records on Stills-to-Movie transition on a PAL camera and resets `+6/+7` to `1/1`, PAL users must apply `Z5` (`s35ogh2880_a1_v2`) with the mode dial on **Movie** (`4K 25p`, `APS-C S35 Shooting ON`) and stay on Movie.
4. **Added `s35t5_a1_v1` (`Y5`/`Y6`, `s35_test5_apply`)** — recommended **first diagnostic** to isolate the 3,840-row mode-`0x12` readout using Sony's stock `5784x3264 -> 4336x2438 -> 3840x2160` stage shifted `+600` rows down and stock `1/1, 1/1` sampling.

## Scope & Warnings

- **AVOID `59.94p` and `50p`.** Drive mode `0x821` is shared across `29.97p` and `59.94p`/`50p`. Neither prototype hooks `0xa17156` or includes `H19`.
- **Encoder steps are unchanged** (`L16` + `L19` + `I19`, or `M19` + `J19` with `--rate30`; putback `J20`, `M20`, `L17`). `Y5`/`Y6` runs standalone (no encoder step).
- **Strictly disjoint from full-frame open gate (`L5`/`R5`/`T5`).** Full-frame steps modify column `2`, indices `2..5`, and records `0xbfe6f4`/`0xbff2ac`/`0xc0b9e4`/`0xc0c59c`. `Z5`/`Z6`/`Y5`/`Y6` modify column `5`, indices `12..13`, and records `0xbffe64`/`0xc00a1c`/`0xc015d4`/`0xc0218c`.

## Designs & Parameters

All inputs are verified against `ILCE-1 4.00` `cpapp-b.bin` SHA-256 `5c8528f46f5a8aa49179089c82b5944ef6b260a859e30a93f53a9b46c4208b12`.

| Parameter | Stock (`0x821`/`0x8c1`) | `s35t5_a1_v1` (`Y5`/`Y6`, diagnostic) | `s35ogh2880_a1_v2` (`Z5`/`Z6`, full S35) |
|---|---|---|---|
| `build_id` | stock | `9572aa1ab11403a48d30c217e597e1cc` | `907f1014a930604733e9bcc15f42dcd8` |
| Active sensor window | `5760 x 3240` | `5760 x 3840` | `5760 x 3840` |
| `lead`, `band`, `A`, `B` | `8`, `1260`, `1341`, `819` | `8`, `956`, `1037`, `969` | `8`, `956`, `1037`, `969` |
| `RO[20,21]`, `LC[4]` | `882`, `1350` | `1032`, `1046` | `1032`, `1046` |
| AF (`+0x20/+0x24/+0x90`, `CROP[9]`, `LC[6]`, `P`) | `14/17/104, 13, 1399, 447` | **stock (unchanged)** | **stock (unchanged)** |
| `sent` / `pic_waits` / `af_waits` | `3274` / `3274` / `3745` | `4345` / `4345` / `3745` | `4345` / `4345` / `3745` |
| First-stage / `Lrc` front end | `4336 x 2438` (`step_h=5441`) | `4336 x 2438` (`+600` rows down, `step_h=5441`) | `4320 x 2880` (`step_h=5461`) |
| Output size | `3840 x 2160` | `3840 x 2160` | `3840 x 2560` |
| Stored record `+4..+7` | `01 01 01 01` | `01 01 01 01` (12 changed bytes) | `01 01 1b 20` = `27/32` (14 changed bytes) |
| `0xa2795e` crop | `4335.6x2438.0` (`3240/3240`, `0.9999x`) | `4335.6x2438.0` (`3240/3240`, `0.9999x`) | `4320.0x2880.0` (`3840/3840`, `1.0000x`) |
| DMM pool `0x57f` (unit `0x43e`, `1 B/px`) | `26,214,400 B` | `22,503,936 B` (`+3,710,464 B`) | `22,503,936 B` (`+3,710,464 B`) |

## Helper Libraries

Built from unmodified `helper/readcheck.c` via `helper_a1/build_s35_og_a1.sh` (`LEVEL=5/6`, `MULTI_REC=1`):

| Step | Design | File | Size | SHA-256 |
|---|---|---|---|---|
| `Z5` (apply) | `s35ogh2880_a1_v2` | `helper_a1/libJit_a1_Z5.so` | `46,272 B` | `2e95e6dd1cdc1094a47cdf052e9ea2f5dd074d6aa744e4abd8869b90a836681d` |
| `Z6` (putback) | `s35ogh2880_a1_v2` | `helper_a1/libJit_a1_Z6.so` | `46,288 B` | `6b61d4bc9b5ae856b9733f7614c52c6cc5cad1844f1d9140887ebf81bd7d0b65` |
| `Y5` (apply) | `s35t5_a1_v1` | `helper_a1/libJit_a1_Y5.so` | `46,208 B` | `fd3a6d1f5c8c05a9a129270cb7ea5e267c2ee19d68dfadf4cc484b53c1dfad91` |
| `Y6` (putback) | `s35t5_a1_v1` | `helper_a1/libJit_a1_Y6.so` | `46,256 B` | `b6b3a9b5f19dcf38a6b40ad31f460ca581553d78d9079997fa745e8048d6cf08` |

## Usage

```bash
# Offline checks (no USB)
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py test5 --s35 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py putback-test5 --s35 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py apply --s35 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py apply --s35 --rate30 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py putback --s35 --selftest

# Rebuild / re-verify offline
FW_ROOT=/path/to/fw_root python3 -B windows/tools/modding/a1/build_s35_og_a1.py
AL_ZIG_PYTHON=/path/to/python-with-ziglang A1_FW_DIR=/path/to/fw_root \
  windows/tools/camera_tests/CT6_memory_read_check/helper_a1/build_s35_og_a1.sh
FW_ROOT=/path/to/fw_root python3 -B windows/tools/modding/a1/verify_s35_og_a1.py
FW_ROOT=/path/to/fw_root python3 -B windows/tools/camera_tests/CT6_memory_read_check/helper_a1/emu_s35_og_write_a1.py

# RAM-only live launchers (run test5 diagnostic first; avoid 59.94p/50p!)
./macos/s35_test5_apply.command
./macos/s35_test5_putback.command
./macos/s35_open_gate_apply.command
./macos/s35_open_gate_apply_rate30.command
./macos/s35_open_gate_putback.command
```

## What Has NOT Been Tested

- Running `libJit_a1_Z5/Z6.so` or `libJit_a1_Y5/Y6.so` on a physical ILCE-1.
- Sensor readout behavior at `A=1037, B=969, lead=8` in mode `0x12`, AF quality, thermal/timing margins, and `29.97p` / `23.98p` / `25p` real clips.
- `59.94p` / `50p` (explicitly unsupported — avoid!).

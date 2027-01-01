<!-- SPDX-License-Identifier: GPL-3.0-only -->
<!-- Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern> -->
<!-- Copyright (C) 2026 Maximapple (contributor; see NOTICE) -->
<!-- Based on Arcane Lantern's A1 open gate test kit (https://github.com/ArcaneLantern); terms and credits in NOTICE. -->

# A1 (ILCE-1 4.00) Super 35 Open Gate Prototype (`s35ogh2880_a1_v3`, `s35t5_a1_v3` & `s35t7_a1_v1`)

> **STATUS: `OFFLINE-EMULATED ONLY — not yet tested on physical hardware`.**
> Rebased onto **Kit 0.15** (`ff7479c`). Three minimal, **RAM-only** sensor-side steps for issue `#5` of `ArcaneLantern/a1-open-gate-test`. None touches flash storage, boot configuration, or any full-frame open-gate `.so` / design JSON / pinned SHA-256. A cold boot (battery out for 10 seconds) restores stock completely.

## Attribution & License

Based on **Arcane Lantern's A1 open gate test kit** (<https://github.com/ArcaneLantern>), licensed under `GPL-3.0-only` with the section 7 terms in [NOTICE](NOTICE). Built on the existing `readcheck.c` write helper (`LEVEL=5/6`, `MULTI_REC=1` for `Z5`/`Z6`/`Y5`/`Y6`; `LEVEL=16/17`, `WORDS_H` for `X16`/`X17`).

## What Changed From `s35t5_a1_v2`

1. **`s35t5_a1_v2` hardware result & `hw[0x1454] >> 16` fix (`s35t5_a1_v3`)** — `s35t5_a1_v2` (`Y5`, commit `5703b8b`) ran on hardware (A1 4.00 NTSC 23.98p S35 ON): Check READY, `Y5` DONE, all 18 sites read back. **Progress:** unlike `s35ogh2880_a1_v1` (dead black), the screen briefly showed a garbled picture before restarting with `CAM_VD_SEQUENCE` `pc 0x42b1ba`, `lr 0x42b1ad` (`11` unfinished frames, mode `0x8c1`). Firmware audit of `writeIifPreSgcTable` (`0x251a64`) confirmed that `SgcTable+0x2b6` / `ZafSgcTable+0xca` (`hw[0x1454] >> 16`) stays at `P + black + lead` (`479` for S35, `473` for 8K) in **every** active-`IifPre` (`hw[0x1444] == 0`) movie record on both `a1_400` and `a1m2_400`. `s35t5_a1_v2` had fitted `+0x2b6` from the 4 bypassed-`IifPre` `FAMILY` modes and erroneously shifted `hw[0x1454] >> 16` from `479 -> 1079`. `s35t5_a1_v3` keeps `hw[0x1454] >> 16 = 479` stock in both `SgcTable` and `ZafSgcTable` while keeping `ZafSgcTable+0xb4 = 4344`. (`s35ogh2880_a1_v3` / `Z5` already kept `479` and is byte-identical.)
2. **New `s35t7_a1_v1` (`X16`/`X17`) A-only diagnostic** — 2 bytes in `cpapp-b.bin` RAM (`0xfc6139: 0x3d -> 0x4d`, `0xfc6159: 0x05 -> 0x04`): shifts IMX610E column 5 `start A` from `1341 -> 1101` (`-240` rows = `7.4%` upward shift, `5 mod 8`, `13 mod 16`, `21 mod 60` so zero AF-map shift modulo 60), leaving `B = 819` and all tables/records 100% stock. Isolates whether shifting `A` alone breaks mode `0x12` or whether `B = 969` (above stock `819`, the largest `on=1` `B` in Sony's IMX610E matrix) is the limit.

## Earlier Changes

- **`s35t5_a1_v1` -> `s35t5_a1_v2` / `s35ogh2880_a1_v3`:** `ZafSgcTable` (`0xc220c4` / `0xc22334`) active `IifPre` sync (`+0xb4: 3744 -> 4344`) because mode `0x12` sets `+0x2a8 == +0xbc == 0` (`IifPre` active) and `CamCore` and `Zaf` share the same `IifPre` singleton (`hw_mgr + 0x287c`).
- **`s35ogh2880_a1_v1` -> `v2`:** Restored stock AF & `lead=8`; patched stored-record vertical sampling `+6/+7 = 1b 20` (`27/32`) so `0xa2795e` takes all `2,880` rows; documented PAL apply-on-Movie rule.

## Scope & Warnings

- **AVOID `59.94p` and `50p`.** Drive mode `0x821` is shared across `29.97p` and `59.94p`/`50p`. None of these prototypes hooks `0xa17156` or includes `H19`.
- **Encoder steps are unchanged** (`L16` + `L19` + `I19`, or `M19` + `J19` with `--rate30`; putback `J20`, `M20`, `L17`). `Y5`/`Y6` and `X16`/`X17` run standalone (no encoder step).
- **Strictly disjoint from full-frame open gate (`L5`/`R5`/`T5`/`P16`).** Full-frame steps modify column `2`, indices `2..5`, and records `0xbfe6f4`/`0xbff2ac`/`0xc0b9e4`/`0xc0c59c`. `Z5`/`Z6`/`Y5`/`Y6`/`X16`/`X17` modify column `5`, indices `12..13`, and records `0xbffe64`/`0xc00a1c`/`0xc015d4`/`0xc0218c`.

## Designs & Parameters

All inputs are verified against `ILCE-1 4.00` `cpapp-b.bin` SHA-256 `5c8528f46f5a8aa49179089c82b5944ef6b260a859e30a93f53a9b46c4208b12`.

| Parameter | Stock (`0x821`/`0x8c1`) | `s35t7_a1_v1` (`X16`/`X17`, A-only) | `s35t5_a1_v3` (`Y5`/`Y6`, bottom-band) | `s35ogh2880_a1_v3` (`Z5`/`Z6`, full S35) |
|---|---|---|---|---|
| `build_id` | stock | `3aaa7a461cacfe0ff2487ee3a4c2f8db` | `497547dd79a46001e57e84c378230162` | `91dee13b3b905fb462726e3ed0ace4a1` |
| Active sensor window | `5760 x 3240` | `5760 x 3240` (`-240` rows up) | `5760 x 3840` | `5760 x 3840` |
| `lead`, `band`, `A`, `B` | `8`, `1260`, `1341`, `819` | `8`, `1260`, **`1101`**, `819` | `8`, `956`, `1037`, `969` | `8`, `956`, `1037`, `969` |
| `RO[20,21]`, `LC[4]` | `882`, `1350` | stock | `1032`, `1046` | `1032`, `1046` |
| AF (`+0x20/+0x24/+0x90`, `CROP[9]`, `LC[6]`, `P`) | `14/17/104, 13, 1399, 447` | **stock (unchanged)** | **stock (unchanged)** | **stock (unchanged)** |
| `ZafSgcTable` (`0xc220c4`/`0xc22334`) | `+0xb4=3744, +0xca=479` | stock (`+0xb4=3744, +0xca=479`) | `+0xb4=4344, +0xca=479` (stock) | `+0xb4=4344, +0xca=479` (stock) |
| `sent` / `pic_waits` / `af_waits` | `3745` / `3745` / `3745` | `3745` / `3745` / `3745` | `4345` / `4345` / `4345` | `4345` / `4345` / `4345` |
| First-stage / `Lrc` front end | `4336 x 2438` (`step_h=5441`) | stock | `4336 x 2438` (`+600` rows down, `step_h=5441`) | `4320 x 2880` (`step_h=5461`) |
| Output size | `3840 x 2160` | `3840 x 2160` | `3840 x 2160` | `3840 x 2560` |
| Stored record `+4..+7` | `01 01 01 01` | stock (unchanged) | `01 01 01 01` (12 changed bytes) | `01 01 1b 20` = `27/32` (14 changed bytes) |
| `0xa2795e` crop | `4335.6x2438.0` (`3240/3240`, `0.9999x`) | stock | `4335.6x2438.0` (`3240/3240`, `0.9999x`) | `4320.0x2880.0` (`3840/3840`, `1.0000x`) |
| DMM pool `0x57f` (unit `0x43e`, `1 B/px`) | `26,214,400 B` | stock | `22,503,936 B` (`+3,710,464 B`) | `22,503,936 B` (`+3,710,464 B`) |

## Helper Libraries

Built from unmodified `helper/readcheck.c` via `helper_a1/build_s35_og_a1.sh` (`LEVEL=5/6` or `LEVEL=16/17`):

| Step | Design | File | Size | SHA-256 |
|---|---|---|---|---|
| `Z5` (apply) | `s35ogh2880_a1_v3` | `helper_a1/libJit_a1_Z5.so` | `46,480 B` | `81c6b1eec25c530d0a2d052108e875ab4e86033ae7ecd5125b7e1dae2af3ff19` |
| `Z6` (putback) | `s35ogh2880_a1_v3` | `helper_a1/libJit_a1_Z6.so` | `46,480 B` | `4dcd257a8f8a833821675d59458dbf27cdb93f1b6d7ba7d43ac28cfbcc2bdfe9` |
| `Y5` (apply) | `s35t5_a1_v3` | `helper_a1/libJit_a1_Y5.so` | `46,400 B` | `a8c0bb1a2fdba61cfd5dba24ab098f55d40e442c64bc857084364915d6a38707` |
| `Y6` (putback) | `s35t5_a1_v3` | `helper_a1/libJit_a1_Y6.so` | `46,448 B` | `743a6a3f89d2c36f1ab0e7a9669c265fb10818ba2235a0b0bf25e12ee0229df3` |
| `X16` (apply) | `s35t7_a1_v1` | `helper_a1/libJit_a1_X16.so` | `16,696 B` | `3462ebebaa028ddd3270f897afd24077fb6e4ddb61b5b46b62a5d7a62cdae7e7` |
| `X17` (putback) | `s35t7_a1_v1` | `helper_a1/libJit_a1_X17.so` | `16,696 B` | `b6fdd1363caf98d91e8eec3ba9d6511221f74132e1720a01982128542b35984e` |

## Usage

```bash
# Offline checks (no USB)
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py test5 --s35 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py putback-test5 --s35 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py test7 --s35 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py putback-test7 --s35 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py apply --s35 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py apply --s35 --rate30 --selftest
python3 -B windows/tools/camera_tests/CT6_memory_read_check/a1_apply.py putback --s35 --selftest

# Rebuild / re-verify offline
FW_ROOT=/path/to/fw_root python3 -B windows/tools/modding/a1/build_s35_og_a1.py
AL_ZIG_PYTHON=/path/to/python-with-ziglang A1_FW_DIR=/path/to/fw_root \
  windows/tools/camera_tests/CT6_memory_read_check/helper_a1/build_s35_og_a1.sh
FW_ROOT=/path/to/fw_root python3 -B windows/tools/modding/a1/verify_s35_og_a1.py
FW_ROOT=/path/to/fw_root python3 -B windows/tools/camera_tests/CT6_memory_read_check/helper_a1/emu_s35_og_write_a1.py

# RAM-only live launchers (test order: s35_test5_apply first; if clean -> s35_open_gate_apply, else -> s35_test7_window)
./macos/s35_test5_apply.command
./macos/s35_test5_putback.command
./macos/s35_test7_window.command
./macos/s35_test7_putback.command
./macos/s35_open_gate_apply.command
./macos/s35_open_gate_apply_rate30.command
./macos/s35_open_gate_putback.command
```

## What Has NOT Been Tested

- `s35t5_a1_v1` (`Y5`, without `ZafSgcTable` sync): **Run on camera (restarted twice with `FW: Lost CamCoreL0 out` / `FW: S-Ele Refresh ng force exception`, `pc 0x42b1ba`).**
- `s35t5_a1_v2` (`Y5`, with `ZafSgcTable +0xb4` AND `+0xca=1079` bug): **Run on camera (garbled picture briefly before restart with `CAM_VD_SEQUENCE` `pc 0x42b1ba`, `lr 0x42b1ad`, 11 unfinished frames, mode `0x8c1`).**
- `s35t5_a1_v3` (`Y5`/`Y6`), `s35t7_a1_v1` (`X16`/`X17`), and `s35ogh2880_a1_v3` (`Z5`/`Z6`): **OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**
- Sensor readout behavior at `A=1037, B=969, lead=8` (and A-only `A=1101, B=819`) in mode `0x12`, AF quality, thermal/timing margins, and `29.97p` / `23.98p` / `25p` real clips.
- `59.94p` / `50p` (explicitly unsupported — avoid!).

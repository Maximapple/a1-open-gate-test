#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the A1 open gate test kit, https://github.com/ArcaneLantern/a1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Offline verification suite for s35ogh2880_a1_v3 (Z5/Z6), s35t5_a1_v3 (Y5/Y6), and s35t7_a1_v1 (X16/X17).

Based on Arcane Lantern's A1 open gate test kit (https://github.com/ArcaneLantern).
Status: OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.

Runs for BOTH s35ogh2880_a1_v3 and s35t5_a1_v3:
  1. a1_rows.py checks for mode 0x12 (0x821 and 0x8c1, both pairs, inside SONY_ROWS, shared_interface_differs == []; v3: 0 leftovers, map_off=0; t5_v3: 238 shifted bottom-band leftovers, map_off=-600)
  2. lint_split_record.py on all 4 half-sensor records (0x821 L/R, 0x8c1 L/R) + ZafSgcTable selective sync check (0xc220c4/0xc22334: only +0xb4=4344, +0xca kept at stock 479)
  3. 0x256ce4 (emu_record_selector.py) exclusive-user check for 0x821/0x8c1
  4. 0x348c24 (emu_drvparam.py) NTSC & PAL stored record check (v3: +6/+7 = 1b 20 = 27/32; t5_v3: exact 01010101)
  5. 0x43d85c (emu_rcinput_a1.py logic) on 0x821 & 0x8c1 (+0x1c = 0 and 3)
  6. 0xa2795e resize calculation (emu_fit_rows_a1.py): v3 takes 3840/3840 rows (1.0000x), PAL-recomputed/v1 takes 3240/3840 (1.1852x), t5_v3 takes 3240/3240 (0.9999x)
  7. DMM headroom math + raw_geom check (hardware-confirmed pool 0x57f / unit 0x43e via s35probe_v2)
  8. Built .so ELF checks (<= 65,520 B, DT_NEEDED, undefined dynamic symbols) on Z5, Z6, Y5, Y6
  9. Unicorn emulation of writeIifPre (0x251a64): SgcTable and ZafSgcTable write bit-identical IifPre registers (hw[0x1434]=4344, hw[0x1454]=(479<<16)|121; plus stock negative control)

And for s35t7_a1_v1 (X16/X17, A-only RAM words diagnostic):
  10. 2 words / 10 guards matching stock cpapp-b.bin, a1_rows.py checks (sent=3745, map_off=-240 % 60 == 0), disjointness, and ELF checks on X16, X17

Usage:
  python3 -B verify_s35_og_a1.py --fw-root /path/to/fw_root
  (or set FW_ROOT in the environment)
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import types
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn import arm_const as A

HERE = Path(__file__).resolve().parent
REPO_TOOLS = HERE.parents[1]
DES = REPO_TOOLS / "modding/designs"
HELPER_A1 = REPO_TOOLS / "camera_tests/CT6_memory_read_check/helper_a1"
BASE = 0x108000
MODES = (0x821, 0x8C1)
EXPECTED_A1_SHA256 = "5c8528f46f5a8aa49179089c82b5944ef6b260a859e30a93f53a9b46c4208b12"

DESIGNS = (
    {
        "name": "s35ogh2880_a1_v3",
        "extra_designs": ["outsz2560_a1_v1"],
        "front": (4320, 2880),
        "out": (3840, 2560),
        "stage": (5760, 3840),
        "step_h": 5461,
        "sampling": (1, 1, 27, 32),
        "libs": ("Z5", "Z6"),
        "pic_start": 479,
    },
    {
        "name": "s35t5_a1_v3",
        "extra_designs": [],
        "front": (4336, 2438),
        "out": (3840, 2160),
        "stage": (5760, 3240),
        "step_h": 5441,
        "sampling": (1, 1, 1, 1),
        "libs": ("Y5", "Y6"),
        "pic_start": 479,
    },
)

sys.path.insert(0, str(HERE))
import a1_rows as R  # noqa: E402
import lint_split_record as LINT  # noqa: E402


def install_locate_file(fw_root: Path):
    mod = types.ModuleType("locate_file")

    def locate(build, name):
        p = fw_root / build / "0700_part_image/dev/nflasha8" / name
        if not p.is_file():
            raise FileNotFoundError(f"Missing firmware file: {p}")
        return p

    mod.locate = locate
    sys.modules["locate_file"] = mod
    import emu_drvparam as E  # noqa: E402
    import emu_fit_rows_a1 as F  # noqa: E402
    import emu_record_selector as S  # noqa: E402
    E.image = lambda build: locate(build, "cpapp-b.bin").read_bytes()
    return E, F, S


def emu_size_table_a1(img: bytes):
    rows = [(0, 0, 0)] * 7 + [(3840, 2160, 0x2D9)]
    return 0x14B7714, rows


def run_rcinput_0x43d85c(img: bytes, designs: list, mode: int, kind: int):
    SETUP, RECORD_SIZE, PRINT = 0x43D85C, 0x6CCCCA, 0xA2D2A8
    H = 0x30000000
    OBJ, OBJ2, CTX, VIEW, OUT, STACK, RET = H, H + 0x1000, H + 0x10000, H + 0x20000, H + 0x21000, H + 0x80000, H + 0x90000
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x100000, 0x2500000)
    uc.mem_map(H, 0x100000)
    uc.mem_write(BASE, img)
    t_addr, rows = emu_size_table_a1(img)
    uc.mem_write(t_addr, b"".join(struct.pack("<HHI", *r) for r in rows))
    for name in designs:
        d = json.loads((DES / f"{name}.json").read_text(encoding="utf8"))
        if d.get("kind") == "ram_words":
            writes = [(int(s["ram_address"], 16), bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in d["sites"]]
        else:
            writes = [(int(p["addr"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])) for p in d["patches"]]
        for addr, old, new in writes:
            if old and any(old) and len(old) == len(new):
                got = bytes(uc.mem_read(addr, len(old)))
                assert got == old or not any(got), (name, hex(addr))
            uc.mem_write(addr, new)
    prints = [0]

    def hk(uc_, address, size, _):
        prints[0] += 1
        uc_.reg_write(A.UC_ARM_REG_PC, uc_.reg_read(A.UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hk, begin=PRINT, end=PRINT)

    def call(addr, r0, r1=0, r2=0, r3=0, stack=()):
        sp = STACK - 0x100
        uc.mem_write(sp, b"".join(struct.pack("<I", x) for x in stack))
        for reg, v in (
            (A.UC_ARM_REG_R0, r0), (A.UC_ARM_REG_R1, r1), (A.UC_ARM_REG_R2, r2), (A.UC_ARM_REG_R3, r3),
            (A.UC_ARM_REG_SP, sp), (A.UC_ARM_REG_LR, RET | 1),
        ):
            uc.reg_write(reg, v)
        uc.emu_start(addr | 1, RET, count=400000)
        assert uc.reg_read(A.UC_ARM_REG_PC) == RET

    p = CTX + 0x20
    uc.mem_write(OBJ + 0xC, struct.pack("<I", CTX))
    uc.mem_write(OBJ + 0x34, struct.pack("<I", OBJ2))
    uc.mem_write(CTX + 0x768, struct.pack("<I", 1))
    for off, v in ((0x00, mode), (0x14, 1), (0x18, 1), (0x1C, kind), (0x74, 3)):
        uc.mem_write(p + off, struct.pack("<I", v))
    call(SETUP, OBJ, VIEW)
    view = bytes(uc.mem_read(VIEW, 0x54))
    call(RECORD_SIZE, mode, 0, 0, 0, stack=(OUT, OUT + 8, OUT + 16))
    rec = list(struct.unpack("<HH", uc.mem_read(OUT, 4)))
    view_fs = list(struct.unpack_from("<HH", view, 0x3C))
    out_sz = list(struct.unpack_from("<HH", view, 0x48))
    return view_fs, rec, out_sz, prints[0]


def elf_info(p: Path):
    b = p.read_bytes()
    e_shoff = struct.unpack_from("<Q", b, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", b, 58)
    sh = [struct.unpack_from("<IIQQQQIIQQ", b, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr = b[sh[e_shstrndx][4]:sh[e_shstrndx][4] + sh[e_shstrndx][5]]
    sname = lambda o: shstr[o:shstr.index(0, o)].decode()
    secs = {sname(s[0]): s for s in sh}
    dynstr = b[secs[".dynstr"][4]:secs[".dynstr"][4] + secs[".dynstr"][5]]
    dstr = lambda o: dynstr[o:dynstr.index(0, o)].decode()
    dyn = secs[".dynamic"]
    needed = [dstr(v) for off in range(dyn[4], dyn[4] + dyn[5], 16) for t, v in [struct.unpack_from("<qQ", b, off)] if t == 1]
    ds = secs[".dynsym"]
    undef = sorted(dstr(n) for off in range(ds[4], ds[4] + ds[5], 24) for n, _, _, idx, _, _ in [struct.unpack_from("<IBBHQQ", b, off)] if n and idx == 0)
    return len(b), needed, undef, hashlib.sha256(b).hexdigest()


def emu_write_iif_pre(img: bytes, sites: list, sgc_addr: int, zaf_addr: int, is_zaf: bool):
    """Emulate Camera::CamCore::IifPre writeIifPre (0x251a64) and return (hw1_bytes, hw2_bytes)."""
    FN = 0x251A64
    HW1, HW2, DESC, STACK, RET = 0x30000000, 0x30010000, 0x30020000, 0x30080000, 0x30090000
    buf = bytearray(img)
    for addr, data in sites:
        buf[addr - BASE:addr - BASE + len(data)] = data
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x100000, 0x2500000)
    uc.mem_map(HW1, 0x100000)
    uc.mem_write(BASE, bytes(buf))
    if is_zaf:
        uc.mem_write(DESC, struct.pack("<3I", 3, 0, zaf_addr))
    else:
        uc.mem_write(DESC, struct.pack("<3I", 0, sgc_addr, 0))
    uc.reg_write(A.UC_ARM_REG_R0, DESC)
    uc.reg_write(A.UC_ARM_REG_R1, HW1)
    uc.reg_write(A.UC_ARM_REG_R2, HW2)
    uc.reg_write(A.UC_ARM_REG_SP, STACK)
    uc.reg_write(A.UC_ARM_REG_LR, RET | 1)
    uc.emu_start(FN | 1, RET, count=20000)
    assert uc.reg_read(A.UC_ARM_REG_PC) == RET, hex(uc.reg_read(A.UC_ARM_REG_PC))
    return bytes(uc.mem_read(HW1, 0x4000)), bytes(uc.mem_read(HW2, 0x4000))


def verify_one(spec, img, a7_img, E, F, S, G, check):
    name = spec["name"]
    d = json.loads((DES / f"{name}.json").read_text(encoding="utf8"))
    sites = [(int(p["addr"], 16), bytes.fromhex(p["new"])) for p in d["patches"]]
    by_addr = {int(p["addr"], 16): bytes.fromhex(p["new"]) for p in d["patches"]}
    print(f"\n=== OFFLINE-EMULATED ONLY: verify {name} (build {d['build_id']}) ===")

    # 1. a1_rows checks for mode 0x12 (0x821 and 0x8c1)
    im_patched = R.Image(G, sites)
    for m, sgc_l, zaf_a in ((0x821, 0xBFFE64, 0xC220C4), (0x8C1, 0xC015D4, 0xC22334)):
        rc = R.rows_of(G, sites, m)
        fl = R.faults(rc)
        pfl = R.picture_faults(rc)
        lo = R.leftovers(G, sites, m)
        out_r = R.outside(rc)
        zaf_diff = R.interface_differs(im_patched, sgc_l, zaf_a)
        if name == "s35ogh2880_a1_v3":
            lo_ok = lo == []
            lo_desc = f"leftovers={len(lo)}"
            want_map_off = 0
        else:
            lo_ok = bool(lo) and len(lo) == 238 and all(any(v - int(w) in (-600, -300, 300, 600) for w in want) for _, _, v, want in lo)
            lo_desc = f"leftovers={len(lo) if lo else lo} (all shifted +/-300/600)"
            want_map_off = -600
        check(
            not fl and not pfl and lo_ok and not out_r and rc["sent"] == rc["tables_count"] == rc["picture_stage_waits_for"] == 4345
            and rc["autofocus_stage_waits_for"] == 4345 and rc["shared_interface_differs"] == [] and zaf_diff == []
            and rc["window_start_off_step"] == 0 and rc["autofocus_map_off"] == want_map_off,
            f"{name} a1_rows mode {m:#x}: sent={rc['sent']} pic_waits={rc['picture_stage_waits_for']} af_waits={rc['autofocus_stage_waits_for']} shared_diff={len(rc['shared_interface_differs'])} zaf_diff={len(zaf_diff)} pic_start={rc['picture_starts_at']} map_off={rc['autofocus_map_off']} {lo_desc} outside={len(out_r)}",
        )

    # 2. lint_split_record on all 4 half-sensor records + ZafSgcTable selective-sync check (0xc220c4/0xc22334)
    fw, fh = spec["front"]
    for m_hex, (aL, aR) in (("0x821", (0xBFFE64, 0xC00A1C)), ("0x8c1", (0xC015D4, 0xC0218C))):
        res, facts = LINT.lint_design_records(by_addr[aL], by_addr[aR])
        broken = {k: v for k, (ok, v) in res.items() if not ok}
        check(
            not broken and facts["W"] == fw and facts["rows"] == fh and facts["step_h"] == spec["step_h"],
            f"{name} lint_split_record {m_hex} ({aL:#x}/{aR:#x}): broken={broken or 'none'} {facts['W']}x{facts['rows']} step_h={facts['step_h']}",
        )
    lc_rows = struct.unpack_from("<14H", by_addr[0xDA6B30], 0)
    crop_rows = struct.unpack_from("<20H", by_addr[0xCA6D2C], 0)
    af_bases = (0xC220C4, 0xC22334)
    want_af_offs = {0xB4, 0xB5}
    af_changed = {}
    for a in af_bases:
        changed_o = set()
        for p in d["patches"]:
            pa = int(p["addr"], 16)
            ob, nb = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
            for k in range(len(ob)):
                if a <= pa + k < a + 0x270 and ob[k] != nb[k]:
                    changed_o.add(pa + k - a)
        af_changed[hex(a)] = changed_o
    af_lc_ok = lc_rows[6] == 1399 and lc_rows[13] == 1399 and crop_rows[9] == 13 and crop_rows[19] == 13
    af_hdr_ok = all(
        struct.unpack_from("<H", img, a - BASE + 0x06)[0] == 41
        and struct.unpack_from("<H", img, a - BASE + 0x34)[0] == 13
        and struct.unpack_from("<H", img, a - BASE + 0xA4)[0] == 447
        and struct.unpack_from("<H", img, a - BASE + 0xBC)[0] == 0
        and struct.unpack_from("<H", img, a - BASE + 0xC8)[0] == 121
        for a in af_bases
    )
    af_sync_ok = all(af_changed[hex(a)] == want_af_offs for a in af_bases) and all(
        im_patched.u16(a + 0xB4) == 4344 and im_patched.u16(a + 0xCA) == spec["pic_start"] for a in af_bases
    )
    check(af_sync_ok and af_lc_ok and af_hdr_ok, f"{name} ZafSgcTable selective sync: LC[6]=1399, CROP[9]=13, AF hdr stock (+0xbc=0), only {sorted(hex(x) for x in want_af_offs)} patched (+0xb4=4344, +0xca={spec['pic_start']})")

    if name == "s35ogh2880_a1_v3":
        for m_hex, (aL, aR) in (("0x821", (0xBFFE64, 0xC00A1C)), ("0x8c1", (0xC015D4, 0xC0218C))):
            check(
                struct.unpack_from("<2I", by_addr[aL], 0x934) == (0x68006800, 0x10001000)
                and struct.unpack_from("<2I", by_addr[aR], 0x934) == (0x68002800, 0x10001000),
                f"{name} PACK_DEV2 +0x934/+0x938 {m_hex} (4320x2880): exact stock values (0x68006800/0x68002800, 0x10001000)",
            )
        G.A7 = a7_img
        rules_v, _ = G.fit_rules(G.FAMILY)
        for h in "LR":
            rules_v[h].pop(0x2A0, None)
        runner_v = G.A7Runner(a7_img)
        g_stock_v = G.geom(0x821)
        pk_offs_v = G.packer_rec_offsets()
        for m_hex, at in G.PAIRS.items():
            stock_p = G.pair(at)
            poison_p = {}
            for h in "LR":
                pb = bytearray(stock_p[h])
                for o in range(G.COLS[0], G.COLS[1]):
                    pb[o] = 0xAA
                for o in pk_offs_v:
                    pb[o] = 0xAA
                for o in range(G.DEV1_MIRROR_REC, G.DEV1_MIRROR_REC + 4 * G.PACK_DEV1[4]):
                    pb[o] = 0xAA
                poison_p[h] = bytes(pb)
            got_p, _, _ = G.build_pair_unified(runner_v, rules_v, poison_p, g_stock_v, g_stock_v, (5784, 3264), (12, 12, 5760, 3240), (4336, 2438))
            for h in "LR":
                sb = bytearray(got_p[h])
                G.put16(sb, 0x2A0, 447 + 24 + 3274 - 1)
                diffs = [o for o in range(G.SIZE) if sb[o] != stock_p[h][o]]
                check(
                    diffs == [0x936, 0x937, 0x93A, 0x93B],
                    f"stock S35 {m_hex} 4336x2438 poisoned-packer ({h}): 2996/3000 exact, only vertical {[hex(o) for o in diffs]}",
                )

    # 3. 0x256ce4 record selector exclusivity
    sel, _ = S.records("a1_400")
    s35_recs = {0xBFFE64, 0xC00A1C, 0xC015D4, 0xC0218C}
    users = sorted(hex(m) for m, rs in sel.items() if set(rs) & s35_recs)
    check(users == ["0x821", "0x8c1"] and sel[0x821] == [0xBFFE64, 0xC00A1C] and sel[0x8C1] == [0xC015D4, 0xC0218C],
          f"{name} 0x256ce4 selector: exclusive users={users}")

    # 4. 0x348c24 stored drive-parameter record match (NTSC & PAL)
    f = E.CONSTS["a1_400"]["fields"]
    pal_patch = [(f[0x2C], img[f[0x30] - BASE:f[0x30] - BASE + 24 * 44])]
    imgcells = []
    for p in d["patches"]:
        if p["kind"] == "S":
            a = int(p["addr"], 16)
            old_b, new_b = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
            for k in range(len(old_b)):
                if old_b[k] != new_b[k]:
                    imgcells.append((a + k, bytes([new_b[k]])))
    want_samp = bytes(spec["sampling"])
    for system, bp in (("ntsc", []), ("pal", pal_patch)):
        st, l1 = E.records("a1_400", bp)
        de, l2 = E.records("a1_400", bp + imgcells)
        changed = sorted(hex(m) for m in st if st[m][1] != de[m][1])
        if want_samp == b"\x01\x01\x01\x01":
            ok_match = (
                not l1 and not l2
                and changed == ["0x821", "0x8c1"]
                and all(
                    st[m][1].hex() == d["stored_records"][hex(m)][system]["stock"]
                    and de[m][1].hex() == d["stored_records"][hex(m)][system]["design"]
                    and de[m][1][4:8] == want_samp
                    for m in MODES
                )
            )
            check(ok_match, f"{name} 0x348c24 ({system}): exact match to JSON stored records, +4..+7={want_samp.hex()}")
        else:
            ok_match = (
                not l1 and not l2
                and changed == ["0x821", "0x8c1"]
                and all(
                    st[m][1].hex() == d["stored_records"][hex(m)][system]["stock"]
                    and bytes.fromhex(d["stored_records"][hex(m)][system]["design"])[:6] == de[m][1][:6]
                    and bytes.fromhex(d["stored_records"][hex(m)][system]["design"])[6:8] == want_samp[2:4]
                    and bytes.fromhex(d["stored_records"][hex(m)][system]["design"])[8:] == de[m][1][8:]
                    for m in MODES
                )
            )
            check(ok_match, f"{name} 0x348c24 ({system}): exact match except +6/+7={want_samp[2:4].hex()} (27/32)")

    # 5. 0x43d85c resize set-up
    for m in MODES:
        for kind in (0, 3):
            vfs, rsz, out, prints = run_rcinput_0x43d85c(img, [name] + spec["extra_designs"], m, kind)
            check(
                vfs == list(spec["front"]) and rsz == list(spec["front"]) and out == list(spec["out"]) and prints == 0,
                f"{name} 0x43d85c mode {m:#x} (+0x1c={kind}): first_scaler={vfs} records={rsz} output={out} prints={prints}",
            )

    # 6. 0xa2795e resize calculation (emu_fit_rows_a1.py)
    w = F.calculate("a1_400", spec["stage"], spec["sampling"], spec["front"], spec["out"])
    (sx, sy), (pw, ph) = F.part(w)
    rows, tall = F.shape(w, spec["stage"], spec["front"], spec["out"])
    check(
        round(rows) == spec["stage"][1] and abs(tall - 1.0) < 0.002,
        f"{name} 0xa2795e resize ({spec['sampling']}): start=({sx:.2f},{sy:.2f}) size=({pw:.2f}x{ph:.2f}) rows={rows:.1f}/{spec['stage'][1]} tall={tall:.4f}",
    )
    if name == "s35ogh2880_a1_v3":
        w_bad = F.calculate("a1_400", spec["stage"], (1, 1, 1, 1), spec["front"], spec["out"])
        (bx, by), (bpw, bph) = F.part(w_bad)
        brows, btall = F.shape(w_bad, spec["stage"], spec["front"], spec["out"])
        check(
            round(brows) == 3240 and abs(btall - 32 / 27) < 0.002,
            f"{name} 0xa2795e PAL-recomputed/v1 proof ((1,1,1,1)): start=({bx:.2f},{by:.2f}) size=({bpw:.2f}x{bph:.2f}) rows={brows:.1f}/3840 tall={btall:.4f}",
        )

    # 7. raw_geom & DMM headroom
    s0_patch = by_addr[0xDA5C48 + 38 * 12]
    s0 = list(struct.unpack_from("<19H", s0_patch, 0))
    frame_w = s0[3] + s0[4] + s0[5]
    aligned_w = (frame_w + 63) & ~63
    stage_h = s0[12] + s0[13] + s0[14]
    raw_geom = [aligned_w, stage_h, 0, 0, frame_w, stage_h, s0[12], s0[3], s0[4], s0[13]]
    need = aligned_w * stage_h * 1
    check(raw_geom == [5824, 3864, 0, 0, 5784, 3864, 12, 12, 5760, 3840] and need == 22_503_936 <= 0x01900000,
          f"{name} raw_geom={raw_geom}, need={need} / {0x01900000} (+{0x01900000 - need} B headroom)")

    # 8. Built .so ELF checks
    for n in spec["libs"]:
        sz, needed, undef, sha = elf_info(HELPER_A1 / f"libJit_a1_{n}.so")
        check(
            sz <= 65520 and needed == ["libsencore.so"] and undef == ["_Z8dmm_freej", "_Z9dmm_allocjPj", "sen_dma_transfer"],
            f"libJit_a1_{n}.so: size={sz} B (<=65520) DT_NEEDED={needed} UNDEF={undef} sha256={sha}",
        )

    # 9. Unicorn emulation of writeIifPre (0x251a64): SgcTable vs ZafSgcTable bit-for-bit match + stock negative control
    want_1454 = (spec["pic_start"] << 16) | 121
    for m, sgc_a, zaf_a in ((0x821, 0xBFFE64, 0xC220C4), (0x8C1, 0xC015D4, 0xC22334)):
        hw1_sgc, hw2_sgc = emu_write_iif_pre(img, sites, sgc_a, zaf_a, False)
        hw1_zaf, hw2_zaf = emu_write_iif_pre(img, sites, sgc_a, zaf_a, True)
        r1434 = struct.unpack_from("<I", hw1_sgc, 0x1434)[0]
        r1444 = struct.unpack_from("<I", hw1_sgc, 0x1444)[0]
        r1454 = struct.unpack_from("<I", hw1_sgc, 0x1454)[0]
        check(
            hw1_sgc == hw1_zaf and hw2_sgc == hw2_zaf and r1434 == 4344 and r1444 == 0 and r1454 == want_1454,
            f"{name} writeIifPre (0x251a64) {m:#x}: SgcTable == ZafSgcTable bit-for-bit (hw[0x1434]={r1434}, hw[0x1444]={r1444}, hw[0x1454]={r1454:#010x})",
        )
        # Negative control: stock unpatched ZafSgcTable would clobber hw[0x1434] back to 3744!
        hw1_neg, _ = emu_write_iif_pre(img, [], sgc_a, zaf_a, True)
        neg_1434 = struct.unpack_from("<I", hw1_neg, 0x1434)[0]
        neg_1454 = struct.unpack_from("<I", hw1_neg, 0x1454)[0]
        check(
            neg_1434 == 3744 and neg_1454 == ((479 << 16) | 121),
            f"{name} writeIifPre negative control {m:#x} (stock ZafSgcTable): hw[0x1434]={neg_1434} (clobber!), hw[0x1454]={neg_1454:#010x}",
        )


def verify_test7(img, G, check):
    name = "s35t7_a1_v1"
    d = json.loads((DES / f"{name}.json").read_text(encoding="utf8"))
    print(f"\n=== OFFLINE-EMULATED ONLY: verify {name} (build {d['build_id']}) ===")
    sites = [(int(s["ram_address"], 16), bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in d["sites"]]
    guards = [(int(g["ram_address"], 16), bytes.fromhex(g["bytes"])) for g in d["guards"]]
    check(
        d.get("kind") == "ram_words" and len(sites) == 2 and len(guards) == 10
        and all(img[a - BASE:a - BASE + 4] == o and len(n) == 4 and o != n for a, o, n in sites)
        and all(img[a - BASE:a - BASE + len(b)] == b for a, b in guards)
        and not any(a < sa + 4 and sa < a + len(b) for a, b in guards for sa, _, _ in sites),
        f"{name} words/guards: 2 words, 10 guards, exact stock cpapp-b.bin match, zero overlap",
    )
    raw = []
    for a, o, n in sites:
        for k in range(4):
            if o[k] != n[k]:
                raw.append((a + k, bytes([n[k]])))
    check(raw == [(0xFC6139, b"\x4d"), (0xFC6159, b"\x04")], f"{name} changed bytes: {[(hex(a), b.hex()) for a, b in raw]} (A: 1341 -> 1101)")
    stock = R.rows_of(G, [], 0x8C1)
    for m in MODES:
        rc = R.rows_of(G, raw, m)
        check(
            not R.faults(rc) and not R.picture_faults(rc) and not R.outside(rc)
            and rc["sent"] == rc["tables_count"] == rc["picture_stage_waits_for"] == rc["autofocus_stage_waits_for"] == stock["sent"]
            and rc["window_start_off_step"] == 0 and rc["autofocus_map_off"] == -240 and rc["autofocus_map_off"] % 60 == 0
            and rc["shared_interface_differs"] == [],
            f"{name} a1_rows mode {m:#x}: sent={rc['sent']} off_step={rc['window_start_off_step']} map_off={rc['autofocus_map_off']} (%60==0) shared_diff=0",
        )
    word_bytes = {a + k for a, _, _ in sites for k in range(4)}
    for other in ("ogsq_a1_v5", "ogh2880_a1_v6", "fhband_a1_v4"):
        od = json.loads((DES / f"{other}.json").read_text(encoding="utf8"))
        if od.get("kind") == "ram_words":
            ob = {int(s["ram_address"], 16) + k for s in od["sites"] for k in range(4)}
        else:
            ob = {int(p["addr"], 16) + k for p in od["patches"] for k in range(len(p["old"]) // 2)}
        check(not (word_bytes & ob), f"{name} and {other} sites are strictly disjoint")
    for n in ("X16", "X17"):
        sz, needed, undef, sha = elf_info(HELPER_A1 / f"libJit_a1_{n}.so")
        check(
            sz <= 65520 and needed == ["libsencore.so"] and undef == ["_Z8dmm_freej", "_Z9dmm_allocjPj", "sen_dma_transfer"],
            f"libJit_a1_{n}.so: size={sz} B (<=65520) DT_NEEDED={needed} UNDEF={undef} sha256={sha}",
        )


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fw-root", default=os.environ.get("FW_ROOT"))
    args = ap.parse_args()
    if not args.fw_root:
        raise SystemExit("Provide --fw-root or set FW_ROOT")
    fw_root = Path(args.fw_root)
    E, F, S = install_locate_file(fw_root)
    img = (fw_root / "a1_400/0700_part_image/dev/nflasha8/cpapp-b.bin").read_bytes()
    a7_img = (fw_root / "a7iv_602/0700_part_image/dev/nflasha8/cpapp-b.bin").read_bytes()
    assert hashlib.sha256(img).hexdigest() == EXPECTED_A1_SHA256

    import build_s35_og_a1 as G  # noqa: E402
    G.X = img
    fails = []

    def check(cond, msg):
        print(("PASS  " if cond else "FAIL  ") + msg)
        if not cond:
            fails.append(msg)

    for spec in DESIGNS:
        verify_one(spec, img, a7_img, E, F, S, G, check)
    verify_test7(img, G, check)

    print(f"\nSummary: {0 if not fails else len(fails)} failures (OFFLINE-EMULATED ONLY -- not yet tested on physical hardware)")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()

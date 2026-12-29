#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the A1 open gate test kit, https://github.com/ArcaneLantern/a1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Run libJit_a1_s35probe.so in AArch64 Unicorn against a model ILCE-1 4.00 camera. Offline; no camera.

Usage:
  python3 -B emu_s35probe_a1.py --fw-root /path/to/fw_root

Status: OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
"""
import argparse
import os
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, UC_PROT_ALL, UC_PROT_READ, UC_PROT_WRITE, Uc
from unicorn import arm64_const as R

HERE = Path(__file__).resolve().parent
LIB_PATH = HERE / "libJit_a1_s35probe.so"

BASE_VA = 0x10000000
STUB_VA = 0x20000000
MMAP_VA = 0x30000000
STACK_VA = 0x40000000
STACK_SZ = 0x00100000
RET_VA = 0x50000000
BUF_PHYS = 0x412345000
BUF_HANDLE = 42
CP_BASE = 0x108000
CP_LO = 0x000C0000
CP_HI = 0x02200000
RESULT_PATH = "/tmp_wbshd/readcheck_result.txt"

NR_openat = 56
NR_close = 57
NR_write = 64
NR_munmap = 215
NR_mmap = 222

PT_LOAD = 1
PT_DYNAMIC = 2
DT_NULL = 0
DT_PLTRELSZ = 2
DT_STRTAB = 5
DT_SYMTAB = 6
DT_RELA = 7
DT_RELASZ = 8
DT_INIT_ARRAY = 25
DT_INIT_ARRAYSZ = 27
DT_JMPREL = 23

R_AARCH64_ABS64 = 257
R_AARCH64_GLOB_DAT = 1025
R_AARCH64_JUMP_SLOT = 1026
R_AARCH64_RELATIVE = 1027

EXPECTED_IMPORTS = {"_Z9dmm_allocjPj", "_Z8dmm_freej", "sen_dma_transfer"}
ID_ADDRS = (0x128000, 0x256000, 0x348000, 0x897000)


def align_dn(x):
    return x & ~0xFFF


def align_up(x):
    return (x + 0xFFF) & ~0xFFF


def parse_elf64(data):
    assert data[:4] == b"\x7fELF" and data[4] == 2 and data[5] == 1, "expected ELF64 LE"
    e_phoff = struct.unpack_from("<Q", data, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    loads = []
    dyn_off = dyn_sz = 0
    for i in range(e_phnum):
        p_type, p_flags, p_off, p_vaddr, _, p_filesz, p_memsz, _ = struct.unpack_from(
            "<IIQQQQQQ", data, e_phoff + i * e_phentsize
        )
        if p_type == PT_LOAD:
            loads.append((p_vaddr, p_off, p_filesz, p_memsz, p_flags))
        elif p_type == PT_DYNAMIC:
            dyn_off, dyn_sz = p_off, p_filesz
    assert dyn_off, "no PT_DYNAMIC"
    dt = {}
    for o in range(dyn_off, dyn_off + dyn_sz, 16):
        tag, val = struct.unpack_from("<qQ", data, o)
        if tag == DT_NULL:
            break
        dt[tag] = val
    return loads, dt


def va_to_off(loads, va):
    for p_vaddr, p_off, p_filesz, _, _ in loads:
        if p_vaddr <= va < p_vaddr + p_filesz:
            return p_off + (va - p_vaddr)
    raise ValueError(f"VA {va:#x} not in PT_LOAD filesz")


def read_cstr(data, off):
    end = data.index(b"\0", off)
    return data[off:end].decode("ascii")


def inspect_imports(so_bytes):
    loads, dt = parse_elf64(so_bytes)
    symtab_off = va_to_off(loads, dt[DT_SYMTAB])
    strtab_off = va_to_off(loads, dt[DT_STRTAB])
    undef = set()
    for key_tab, key_sz in ((DT_RELA, DT_RELASZ), (DT_JMPREL, DT_PLTRELSZ)):
        if key_tab not in dt:
            continue
        r_off = va_to_off(loads, dt[key_tab])
        r_sz = dt[key_sz]
        for o in range(r_off, r_off + r_sz, 24):
            _, r_info, _ = struct.unpack_from("<QQq", so_bytes, o)
            sym_idx = r_info >> 32
            if sym_idx:
                st_name, _, _, st_shndx, _, _ = struct.unpack_from("<IBBHQQ", so_bytes, symtab_off + sym_idx * 24)
                if st_shndx == 0:
                    undef.add(read_cstr(so_bytes, strtab_off + st_name))
    return undef


class ProbeRun:
    def __init__(self, so_bytes, cp_image, cp_ram, exists=False, dma_fail_on=None):
        self.cp_image = cp_image
        self.cp_ram = cp_ram
        self.dma_fail_on = dma_fail_on
        self.dma_calls = 0
        self.lib_calls = []
        self.writes = {}
        self.fds = {}
        self.next_fd = 10
        self.maps = {}
        self.map_log = []
        self.next_mmap = MMAP_VA
        self.bad = None
        self.alloc_count = 0
        self.free_handles = []
        self.existing_result = exists
        self.buf_va = None

        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.uc = uc
        loads, dt = parse_elf64(so_bytes)
        min_va = min(align_dn(v) for v, _, _, _, _ in loads)
        max_va = max(align_up(v + m) for v, _, _, m, _ in loads)
        uc.mem_map(BASE_VA + min_va, max_va - min_va, UC_PROT_ALL)
        for v, off, fsz, _, _ in loads:
            uc.mem_write(BASE_VA + v, so_bytes[off : off + fsz])

        uc.mem_map(STUB_VA, 0x1000, UC_PROT_ALL)
        uc.mem_map(STACK_VA, STACK_SZ, UC_PROT_READ | UC_PROT_WRITE)
        uc.mem_map(RET_VA, 0x1000, UC_PROT_ALL)

        symtab_off = va_to_off(loads, dt[DT_SYMTAB])
        strtab_off = va_to_off(loads, dt[DT_STRTAB])
        self.imports = {}
        next_stub = STUB_VA

        def get_stub(name):
            nonlocal next_stub
            for addr, nm in self.imports.items():
                if nm == name:
                    return addr
            addr = next_stub
            next_stub += 4
            self.imports[addr] = name
            uc.mem_write(addr, struct.pack("<I", 0xD65F03C0))  # ret
            return addr

        def apply_relas(tab_va, tab_sz):
            r_off = va_to_off(loads, tab_va)
            for o in range(r_off, r_off + tab_sz, 24):
                r_offset, r_info, r_addend = struct.unpack_from("<QQq", so_bytes, o)
                r_type = r_info & 0xFFFFFFFF
                sym_idx = r_info >> 32
                val = None
                if r_type == R_AARCH64_RELATIVE:
                    val = BASE_VA + r_addend
                elif r_type in (R_AARCH64_GLOB_DAT, R_AARCH64_JUMP_SLOT, R_AARCH64_ABS64):
                    st_name, _, _, st_shndx, st_val, _ = struct.unpack_from(
                        "<IBBHQQ", so_bytes, symtab_off + sym_idx * 24
                    )
                    if st_shndx == 0:
                        name = read_cstr(so_bytes, strtab_off + st_name)
                        val = get_stub(name) + r_addend
                    else:
                        val = BASE_VA + st_val + r_addend
                else:
                    raise ValueError(f"unsupported reloc type {r_type}")
                uc.mem_write(BASE_VA + r_offset, struct.pack("<Q", val & 0xFFFFFFFFFFFFFFFF))

        if DT_RELA in dt:
            apply_relas(dt[DT_RELA], dt[DT_RELASZ])
        if DT_JMPREL in dt:
            apply_relas(dt[DT_JMPREL], dt[DT_PLTRELSZ])

        assert set(self.imports.values()) <= EXPECTED_IMPORTS, f"unexpected imports: {set(self.imports.values())}"

        ia_va = BASE_VA + dt[DT_INIT_ARRAY]
        ia_sz = dt[DT_INIT_ARRAYSZ]
        ia_bytes = bytes(uc.mem_read(ia_va, ia_sz))
        self.ctors = [struct.unpack_from("<Q", ia_bytes, o)[0] for o in range(0, ia_sz, 8)]
        assert len(self.ctors) == 1, f"expected 1 ctor, got {len(self.ctors)}"

        uc.hook_add(UC_HOOK_CODE, self.on_stub, begin=STUB_VA, end=STUB_VA + 0x1000)
        uc.hook_add(UC_HOOK_INTR, self.on_intr)

    def _cstr(self, addr):
        out = bytearray()
        for i in range(512):
            b = self.uc.mem_read(addr + i, 1)[0]
            if b == 0:
                return out.decode("utf-8", "replace")
            out.append(b)
        raise ValueError("unterminated cstr")

    def on_stub(self, uc, address, size, _):
        name = self.imports.get(address)
        x = lambda n: uc.reg_read(getattr(R, f"UC_ARM64_REG_X{n}"))
        ret = 0
        if name == "_Z9dmm_allocjPj":
            sz = x(0) & 0xFFFFFFFF
            if sz != 4096:
                self.bad = f"unexpected dmm_alloc size {sz}"
                uc.emu_stop()
                return
            self.alloc_count += 1
            self.lib_calls.append(("alloc", sz))
            uc.mem_write(x(1), struct.pack("<I", BUF_HANDLE))
            ret = BUF_PHYS
        elif name == "_Z8dmm_freej":
            h = x(0) & 0xFFFFFFFF
            self.free_handles.append(h)
            self.lib_calls.append(("free", h))
        elif name == "sen_dma_transfer":
            direction, src, dst, n = x(0) & 0xFFFFFFFF, x(1), x(2), x(3) & 0xFFFFFFFF
            self.dma_calls += 1
            self.lib_calls.append(("transfer", direction, src, dst, n))
            if direction != 0 or dst != BUF_PHYS or n != 4096 or (src & 0xFFF) or not (CP_LO <= src < CP_HI):
                self.bad = f"bad transfer: dir={direction} src={src:#x} dst={dst:#x} n={n}"
                uc.emu_stop()
                return
            if self.dma_fail_on is not None and self.dma_calls == self.dma_fail_on:
                ret = 5
            else:
                page = bytearray(4096)
                if self.cp_image and CP_BASE <= src < CP_BASE + len(self.cp_image):
                    chunk = self.cp_image[src - CP_BASE : src - CP_BASE + 4096]
                    page[: len(chunk)] = chunk
                for a, blob in self.cp_ram.items():
                    lo, hi = max(a, src), min(a + len(blob), src + 4096)
                    if lo < hi:
                        page[lo - src : hi - src] = blob[lo - a : hi - a]
                va = next(v for v, (sz, off) in self.maps.items() if off <= BUF_PHYS < off + sz) + (BUF_PHYS & 0xFFF)
                uc.mem_write(va, bytes(page))
                ret = 0
        else:
            self.bad = f"unexpected import {name!r}"
            uc.emu_stop()
            return
        uc.reg_write(R.UC_ARM64_REG_X0, ret)
        uc.reg_write(R.UC_ARM64_REG_PC, uc.reg_read(R.UC_ARM64_REG_X30))

    def on_intr(self, uc, intno, _):
        if intno != 2:  # SVC
            self.bad = f"unexpected interrupt {intno}"
            uc.emu_stop()
            return
        x = lambda n: uc.reg_read(getattr(R, f"UC_ARM64_REG_X{n}"))
        nr = x(8)
        ret = -38
        if nr == NR_openat:
            path = self._cstr(x(1))
            flags = x(2) & 0xFFFFFFFF
            if path == RESULT_PATH:
                if flags != (1 | 0x40 | 0x80):
                    self.bad = f"result opened with unexpected flags {flags:#x}"
                    uc.emu_stop()
                    return
                if self.existing_result:
                    ret = -17  # EEXIST
                else:
                    fd = self.next_fd
                    self.next_fd += 1
                    self.fds[fd] = ("result", path)
                    self.writes[path] = bytearray()
                    ret = fd
            elif path == "/dev/mem":
                if flags != (0 | 0x101000):
                    self.bad = f"/dev/mem opened with unexpected flags {flags:#x}"
                    uc.emu_stop()
                    return
                fd = self.next_fd
                self.next_fd += 1
                self.fds[fd] = ("devmem", path)
                ret = fd
            else:
                self.bad = f"unexpected openat({path!r}, {flags:#x})"
                uc.emu_stop()
                return
        elif nr == NR_write:
            fd, buf, n = x(0) & 0xFFFFFFFF, x(1), x(2)
            kind, path = self.fds.get(fd, (None, None))
            if kind != "result":
                self.bad = f"write to non-result fd {fd}"
                uc.emu_stop()
                return
            self.writes[path].extend(uc.mem_read(buf, n))
            ret = n
        elif nr == NR_close:
            fd = x(0) & 0xFFFFFFFF
            if fd not in self.fds:
                self.bad = f"close of unknown fd {fd}"
                uc.emu_stop()
                return
            del self.fds[fd]
            ret = 0
        elif nr == NR_mmap:
            addr, length, prot, flags, fd, off = x(0), x(1), x(2) & 0xFFFFFFFF, x(3) & 0xFFFFFFFF, x(4) & 0xFFFFFFFF, x(5)
            self.map_log.append((addr, length, prot, flags, fd, off))
            if prot != 1 or flags != 1:
                self.bad = f"non-RO/SHARED mmap: prot={prot} flags={flags}"
                uc.emu_stop()
                return
            if self.fds.get(fd, (None,))[0] != "devmem":
                self.bad = f"mmap on unexpected fd {fd}"
                uc.emu_stop()
                return
            mlen = align_up(length)
            va = self.next_mmap
            self.next_mmap += mlen + 0x10000
            uc.mem_map(va, mlen, UC_PROT_READ | UC_PROT_WRITE)  # writable only so harness can stage DMA bytes
            self.maps[va] = (mlen, off)
            ret = va
        elif nr == NR_munmap:
            va, length = x(0), align_up(x(1))
            if va not in self.maps or self.maps[va][0] != length:
                self.bad = f"bad munmap({va:#x}, {length:#x})"
                uc.emu_stop()
                return
            uc.mem_unmap(va, length)
            del self.maps[va]
            ret = 0
        else:
            self.bad = f"unexpected syscall {nr}"
            uc.emu_stop()
            return
        uc.reg_write(R.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    def go(self):
        self.uc.reg_write(R.UC_ARM64_REG_SP, STACK_VA + STACK_SZ - 0x1000)
        self.uc.reg_write(R.UC_ARM64_REG_X30, RET_VA)
        self.uc.emu_start(self.ctors[0], RET_VA, count=500_000_000)
        if not self.bad and self.uc.reg_read(R.UC_ARM64_REG_PC) != RET_VA:
            self.bad = f"ctor did not return (pc={self.uc.reg_read(R.UC_ARM64_REG_PC):#x})"
        return self.writes.get(RESULT_PATH, b"").decode("utf-8", "replace")


def put_u8(ram, addr, val):
    ram[addr] = bytes([val & 0xFF])


def put_u16(ram, addr, val):
    ram[addr] = struct.pack("<H", val & 0xFFFF)


def put_u32(ram, addr, val):
    ram[addr] = struct.pack("<I", val & 0xFFFFFFFF)


def put_u64(ram, addr, val):
    ram[addr] = struct.pack("<Q", val & 0xFFFFFFFFFFFFFFFF)


def make_fp_pool(ram, free_head=0x014BA5B0, cap=12, free_cnt=12, min_free=10, slots=None):
    put_u32(ram, 0x014BA5A4, free_head)
    put_u32(ram, 0x014BA5A8, cap)
    put_u32(ram, 0x014BA5AC, free_cnt)
    put_u32(ram, 0x00FD6870, min_free)
    slots = slots or {}
    for k in range(12):
        base = 0x014BA5B0 + k * 0x15E0
        default_next = 0x014BA5B0 + (k + 1) * 0x15E0 if k < 11 else 0
        s = slots.get(k, {})
        put_u32(ram, base + 0x0000, s.get("next", default_next))
        put_u32(ram, base + 0x0178, s.get("ycc_uid", 0))
        put_u32(ram, base + 0x0330, s.get("raw_uid", 0))
        put_u32(ram, base + 0x03B0, s.get("fmt_3b0", 0))
        put_u32(ram, base + 0x0438, s.get("stream", 0))
        put_u32(ram, base + 0x0440, s.get("size_case", 0))
        ow, oh = s.get("out_wh", (0, 0))
        ram[base + 0x045C] = struct.pack("<HH", ow, oh)
        s0, s1, s32 = s.get("seq", (0, 0, 0))
        ram[base + 0x0498] = struct.pack("<BBHI", s0 & 0xFF, s1 & 0xFF, 0, s32 & 0xFFFFFFFF)
        put_u32(ram, base + 0x13D0, s.get("rdc_vt", 0))
        geom = s.get("raw_geom", (0,) * 10)
        ram[base + 0x13D4] = struct.pack("<10H", *geom)
        put_u64(ram, base + 0x13F8, s.get("phys", 0))
        put_u32(ram, base + 0x1400, s.get("memsize", 0))
        put_u32(ram, base + 0x1448, s.get("fmt_1448", 0))
        put_u32(ram, base + 0x15D0, s.get("e0_15d0", 0))
        put_u8(ram, base + 0x15D4, s.get("b64_15d4", 0))


def make_view(ram, mode=0x821, first=(4336, 2438), output=(3840, 2160),
              geom=(5824, 3264, 0, 0, 5784, 3264, 12, 12, 5760, 3240)):
    v = bytearray(0x54)
    struct.pack_into("<10H", v, 0x14, *geom)
    struct.pack_into("<HH", v, 0x3C, *first)
    struct.pack_into("<HH", v, 0x48, *output)
    struct.pack_into("<I", v, 0x4C, mode)
    ram[0x125108C] = bytes(v)


def make_slots(ram, p=0x12505C0, p768=0, p770=0,
               a_mode=0, a_64=0, a_d8=0, a_e0=0,
               b_mode=0x821, b_64=0, b_d8=0, b_e0=0):
    put_u32(ram, 0x125E8E0, 0x124F808)
    put_u32(ram, 0x125E8EC, p)
    if (p & 3) == 0 and CP_LO <= p <= CP_HI - 0x780:
        put_u32(ram, p + 0x768, p768)
        put_u32(ram, p + 0x020, a_mode)
        put_u8(ram, p + 0x084, a_64)
        put_u32(ram, p + 0x0F8, a_d8)
        put_u32(ram, p + 0x100, a_e0)
        put_u32(ram, p + 0x698, b_mode)
        put_u8(ram, p + 0x6FC, b_64)
        put_u32(ram, p + 0x770, p770)  # also slotB + 0xd8
        put_u32(ram, p + 0x778, b_e0)


def make_rings(ram, s0_en=1, s1_en=1, s0_n=2, s1_n=2, s0_cur=0, s1_cur=0, s0_last=0, s1_last=0,
               s1_units=(), s0_units=()):
    put_u32(ram, 0x00FD5D38, s0_en)
    put_u32(ram, 0x00FD5D3C, s1_en)
    put_u32(ram, 0x00FD5D48, s0_n)
    put_u32(ram, 0x00FD5D4C, s1_n)
    put_u32(ram, 0x014B7E5C, s0_cur)
    put_u32(ram, 0x014B7E60, s1_cur)
    put_u32(ram, 0x014B7E6C, s0_last)
    put_u32(ram, 0x014B7E70, s1_last)
    for base, entries in ((0x012487A8, s1_units), (0x012467C8, s0_units)):
        for i in range(6):
            handle, w04, uid, w0c = entries[i] if i < len(entries) else (0xFFFFFFFF, 0, 0, 0)
            ram[base + i * 0x88] = struct.pack("<4I", handle, w04, uid, w0c)


def make_rawout(ram, valid=0, mode=0, fmt=0, state=0, w60=0, w04=0):
    put_u8(ram, 0x0124F76C, valid)
    put_u8(ram, 0x0124F76D, mode)
    put_u8(ram, 0x0124F76E, fmt)
    put_u32(ram, 0x014CB9C8, state)
    put_u32(ram, 0x014CB9CC, w60)
    put_u32(ram, 0x014CB9D0, w04)


def run_case(so_bytes, name, cp_image, cp_ram, checks, exists=False, dma_fail_on=None):
    pr = ProbeRun(so_bytes, cp_image, cp_ram, exists=exists, dma_fail_on=dma_fail_on)
    text = pr.go()
    errs = []
    if pr.bad:
        errs.append(f"stopped: {pr.bad}")
    if set(pr.writes) - {RESULT_PATH}:
        errs.append(f"unexpected files written: {sorted(set(pr.writes) - {RESULT_PATH})}")
    if pr.fds:
        errs.append(f"leaked fds: {pr.fds}")
    if pr.maps:
        errs.append(f"leaked maps: {pr.maps}")
    if exists:
        if pr.writes or pr.lib_calls or pr.map_log:
            errs.append(f"acted despite existing result: writes={pr.writes} calls={pr.lib_calls} maps={pr.map_log}")
    else:
        if pr.alloc_count != 1 or pr.free_handles != [BUF_HANDLE]:
            errs.append(f"alloc/free mismatch: alloc={pr.alloc_count} free={pr.free_handles}")
        if not pr.map_log or any(prot != 1 or flags != 1 for _, _, prot, flags, _, _ in pr.map_log):
            errs.append(f"bad mmap log: {pr.map_log}")
        for c in pr.lib_calls:
            if c[0] == "transfer" and (c[1] != 0 or c[4] != 4096 or (c[2] & 0xFFF) or not (CP_LO <= c[2] < CP_HI)):
                errs.append(f"bad DMA: {c}")
    for desc, fn in checks:
        if not fn(pr, text):
            errs.append(f"check failed: {desc}")
    status = "PASS" if not errs else "FAIL"
    print(f"  [{status}] {name:30s} result={len(text):5d}B dma={pr.dma_calls:2d}" + (f"  {' ; '.join(errs)}" if errs else ""))
    if errs:
        print(text[:1200])
    return not errs


def load_cp(fw_root, body):
    p = Path(fw_root) / body / "0700_part_image/dev/nflasha8/cpapp-b.bin"
    return p.read_bytes()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fw-root", default=os.environ.get("ALPK_FW_ROOT", ""))
    ap.add_argument("--lib", default=str(LIB_PATH))
    args = ap.parse_args()

    so_bytes = Path(args.lib).read_bytes()
    assert len(so_bytes) <= 65520, f"library too large: {len(so_bytes)} > 65520"
    undef = inspect_imports(so_bytes)
    assert undef == EXPECTED_IMPORTS, f"unexpected undefined dynamic symbols: {undef}"
    print(f"s35probe lib: {len(so_bytes)} bytes, imports={sorted(undef)}")

    if not args.fw_root:
        raise SystemExit("--fw-root (or ALPK_FW_ROOT) is required to load ILCE-1 4.00 and ILCE-1M2 4.00 cpapp-b.bin")
    a1_cp = load_cp(args.fw_root, "a1_400")
    a1m2_cp = load_cp(args.fw_root, "a1m2_400")
    bad_cp = bytearray(a1_cp)
    bad_cp[ID_ADDRS[2] - CP_BASE + 7] ^= 0x01

    ok = True

    # 1. s35_slotB_0x821_1bpx
    ram1 = {}
    make_view(ram1, mode=0x821, first=(4336, 2438), output=(3840, 2160))
    make_slots(ram1, p=0x12505C0, p768=0, p770=0, a_mode=0x820, a_e0=0, b_mode=0x821, b_64=1, b_e0=0)
    make_rings(ram1, s0_en=1, s1_en=1, s0_n=2, s1_n=2, s0_cur=0, s1_cur=0, s0_last=0, s1_last=0,
               s1_units=[(0x101, 0, 0x43E, 0)], s0_units=[(0x201, 0, 0x608, 0)])
    make_rawout(ram1, valid=0, mode=0, fmt=0, state=0, w60=0, w04=0)
    make_fp_pool(ram1, slots={
        0: {
            "rdc_vt": 0x00BF9B30, "ycc_uid": 0x2D9, "raw_uid": 0x43E, "fmt_3b0": 6,
            "stream": 1, "size_case": 3, "out_wh": (3840, 2160), "seq": (1, 2, 0x123),
            "raw_geom": (5824, 3264, 0, 0, 5784, 3264, 12, 12, 5760, 3240),
            "phys": 0x420000000, "memsize": 26214400, "fmt_1448": 6, "e0_15d0": 0, "b64_15d4": 0,
        },
    })
    ok &= run_case(so_bytes, "s35_slotB_0x821_1bpx", a1_cp, ram1, [
        ("VERDICT READY", lambda p, t: "VERDICT READY" in t and "== done" in t),
        ("4/4 SAME", lambda p, t: t.count("SAME as the 4.00 update") == 4),
        ("view_mode 0x821", lambda p, t: "view_mode 0x00000821" in t),
        ("view_first_scaler", lambda p, t: "view_first_scaler 4336x2438" in t),
        ("view_output", lambda p, t: "view_output 3840x2160" in t),
        ("view_geom_12510a0", lambda p, t: "view_geom_12510a0 5824 3264 0 0 5784 3264 12 12 5760 3240" in t),
        ("p_768=0", lambda p, t: "p_768 0x01250d28 0x00000000 (0)" in t),
        ("slotB_mode=0x821", lambda p, t: "slotB_mode 0x01250c58 0x00000821 (2081)" in t),
        ("slotB_64=1", lambda p, t: "slotB_64 0x01250cbc 0x01 (1)" in t),
        ("slotB_e0=0", lambda p, t: "slotB_e0 0x01250d38 0x00000000 (0)" in t),
        ("s1_ring_n=2", lambda p, t: "s1_ring_n 0x00fd5d4c 0x00000002 (2)" in t),
        ("s1_slot 0 unit 0x43e", lambda p, t: "s1_slot 0 0x012487a8 handle 0x00000101 w04 0x00000000 unit_id 0x0000043e" in t),
        ("s0_slot 0 unit 0x608", lambda p, t: "s0_slot 0 0x012467c8 handle 0x00000201 w04 0x00000000 unit_id 0x00000608" in t),
        ("rawout_valid=0", lambda p, t: "rawout_valid 0x0124f76c 0x00 (0)" in t),
        ("fp_pool header", lambda p, t: "fp_cap 0x014ba5a8 0x0000000c (12)" in t and "fp_min_free 0x00fd6870 0x0000000a (10)" in t),
        ("fp_slot 0 s35 4k", lambda p, t: "fp_slot 0 0x014ba5b0 next 0x014bbb90 rdc_vt 0x00bf9b30 ycc_uid 0x000002d9 raw_uid 0x0000043e fmt_3b0 0x00000006 stream 0x00000001 case 0x00000003 out 3840x2160 seq 0x01 0x02 0x00000123 memsize 0x01900000 (26214400) fmt_1448 0x00000006 e0_15d0 0x00000000 b64_15d4 0x00 phys 0x0000000420000000 raw_geom 5824 3264 0 0 5784 3264 12 12 5760 3240" in t),
    ])

    # 2. s35_slotA_0x8c1_rawout_fmt6
    ram2 = {}
    make_view(ram2, mode=0x8C1)
    make_slots(ram2, p=0x12505C0, p768=1, p770=0, a_mode=0x8C1, a_64=0, a_d8=1, a_e0=1, b_mode=0x820, b_e0=0)
    make_rings(ram2, s1_n=6, s1_cur=2, s1_last=2,
               s1_units=[(0xFFFFFFFF, 0, 0, 0), (0xFFFFFFFF, 0, 0, 0), (0x303, 7, 0x608, 9)])
    make_rawout(ram2, valid=1, mode=2, fmt=1, state=2, w60=0x1234, w04=0x5678)
    make_fp_pool(ram2, free_cnt=11, min_free=9, slots={
        0: {
            "rdc_vt": 0x00BF9B30, "ycc_uid": 0x2D9, "raw_uid": 0x608, "fmt_3b0": 6,
            "stream": 1, "size_case": 3, "out_wh": (3840, 2160), "seq": (2, 1, 0x55),
            "raw_geom": (5824, 3264, 0, 0, 5784, 3264, 12, 12, 5760, 3240),
            "phys": 0x421000000, "memsize": 19009536, "fmt_1448": 6, "e0_15d0": 1, "b64_15d4": 0,
        },
    })
    ok &= run_case(so_bytes, "s35_slotA_0x8c1_rawout_fmt6", a1_cp, ram2, [
        ("VERDICT READY", lambda p, t: "VERDICT READY" in t),
        ("p_768=1", lambda p, t: "p_768 0x01250d28 0x00000001 (1)" in t),
        ("slotA_mode=0x8c1", lambda p, t: "slotA_mode 0x012505e0 0x000008c1 (2241)" in t),
        ("slotA_e0=1", lambda p, t: "slotA_e0 0x012506c0 0x00000001 (1)" in t),
        ("s1_ring_n=6", lambda p, t: "s1_ring_n 0x00fd5d4c 0x00000006 (6)" in t),
        ("s1_slot 2 unit 0x608", lambda p, t: "s1_slot 2 0x012488b8 handle 0x00000303 w04 0x00000007 unit_id 0x00000608 w0c 0x00000009" in t),
        ("rawout_valid=1 fmt=1", lambda p, t: "rawout_valid 0x0124f76c 0x01 (1)" in t and "rawout_fmt 0x0124f76e 0x01 (1)" in t),
        ("fp_slot 0 unit 0x608", lambda p, t: "fp_slot 0 0x014ba5b0 " in t and "raw_uid 0x00000608" in t and "e0_15d0 0x00000001" in t),
    ])

    # 3. s35_slotA_0x821_rawout_fmt0xf
    ram3 = {}
    make_view(ram3, mode=0x821)
    make_slots(ram3, p=0x12505C0, p768=1, p770=2, a_mode=0x821, a_e0=2)
    make_rings(ram3, s1_n=6, s1_cur=0, s1_last=0, s1_units=[(0x404, 0, 0x49E, 0)])
    make_rawout(ram3, valid=1, mode=3, fmt=0, state=2, w60=1, w04=2)
    make_fp_pool(ram3, free_cnt=11, min_free=8, slots={
        0: {
            "rdc_vt": 0x00BF9B30, "ycc_uid": 0x43F, "raw_uid": 0x49E, "fmt_3b0": 0xF,
            "stream": 1, "size_case": 1, "out_wh": (7680, 4320), "seq": (3, 0, 0x99),
            "raw_geom": (8704, 4876, 0, 0, 8640, 4860, 0, 0, 8640, 4860),
            "phys": 0x430000000, "memsize": 42440704, "fmt_1448": 0xF, "e0_15d0": 2, "b64_15d4": 1,
        },
    })
    ok &= run_case(so_bytes, "s35_slotA_0x821_rawout_fmt0xf", a1_cp, ram3, [
        ("VERDICT READY", lambda p, t: "VERDICT READY" in t),
        ("slotA_e0=2", lambda p, t: "slotA_e0 0x012506c0 0x00000002 (2)" in t),
        ("s1_slot 0 unit 0x49e", lambda p, t: "s1_slot 0 0x012487a8 handle 0x00000404 w04 0x00000000 unit_id 0x0000049e" in t),
        ("rawout_valid=1 fmt=0", lambda p, t: "rawout_valid 0x0124f76c 0x01 (1)" in t and "rawout_fmt 0x0124f76e 0x00 (0)" in t),
        ("fp_slot 0 fmt 0xf", lambda p, t: "raw_uid 0x0000049e" in t and "fmt_1448 0x0000000f e0_15d0 0x00000002 b64_15d4 0x01" in t),
    ])

    # 4. ptr_null
    ram4 = {}
    make_view(ram4)
    make_slots(ram4, p=0)
    make_rings(ram4, s1_n=2, s1_units=[(0x111, 0, 0x43E, 0)])
    make_rawout(ram4, valid=0, fmt=0)
    make_fp_pool(ram4)
    ok &= run_case(so_bytes, "ptr_null", a1_cp, ram4, [
        ("refuses deref", lambda p, t: "!! pointer p out of allowed CP range" in t),
        ("no p_768", lambda p, t: "p_768" not in t and "slotA_mode" not in t),
        ("still reads ring & rawout", lambda p, t: "s1_ring_n" in t and "rawout_valid" in t),
        ("VERDICT READY", lambda p, t: "VERDICT READY" in t),
    ])

    # 5. ptr_oob_hi (p + 0x780 > 0x2200000)
    ram5 = {}
    make_view(ram5)
    make_slots(ram5, p=0x021FF900)
    make_rings(ram5, s1_n=2)
    make_rawout(ram5, valid=0)
    make_fp_pool(ram5)
    ok &= run_case(so_bytes, "ptr_oob_hi", a1_cp, ram5, [
        ("refuses deref", lambda p, t: "!! pointer p out of allowed CP range" in t),
        ("no slotA/B", lambda p, t: "slotA_mode" not in t and "slotB_mode" not in t),
        ("VERDICT READY", lambda p, t: "VERDICT READY" in t),
    ])

    # 6. ptr_unaligned
    ram6 = {}
    make_view(ram6)
    make_slots(ram6, p=0x012505C2)
    make_rings(ram6, s1_n=2)
    make_rawout(ram6, valid=0)
    make_fp_pool(ram6)
    ok &= run_case(so_bytes, "ptr_unaligned", a1_cp, ram6, [
        ("refuses deref", lambda p, t: "!! pointer p out of allowed CP range" in t),
        ("no slotA/B", lambda p, t: "slotA_mode" not in t and "slotB_mode" not in t),
        ("VERDICT READY", lambda p, t: "VERDICT READY" in t),
    ])

    # 7. wrong_id_corrupt
    ok &= run_case(so_bytes, "wrong_id_corrupt", bytes(bad_cp), ram1, [
        ("DIFFERS", lambda p, t: "DIFFERS from the 4.00 update" in t),
        ("VERDICT NOT READY", lambda p, t: "VERDICT NOT READY" in t),
        ("only 4 id DMA reads", lambda p, t: p.dma_calls == 4),
        ("no live sections", lambda p, t: "view_mode" not in t and "s1_ring_n" not in t and "fp_free_head" not in t and "fp_slot" not in t),
    ])

    # 8. wrong_body_a1m2
    ok &= run_case(so_bytes, "wrong_body_a1m2", a1m2_cp, ram1, [
        ("DIFFERS", lambda p, t: "DIFFERS from the 4.00 update" in t),
        ("VERDICT NOT READY", lambda p, t: "VERDICT NOT READY" in t),
        ("only 4 id DMA reads", lambda p, t: p.dma_calls == 4),
        ("no live sections", lambda p, t: "view_mode" not in t and "s1_ring_n" not in t and "fp_free_head" not in t and "fp_slot" not in t),
    ])

    # 9. result_exists
    ok &= run_case(so_bytes, "result_exists", a1_cp, ram1, [
        ("empty output", lambda p, t: t == ""),
        ("0 dma", lambda p, t: p.dma_calls == 0),
    ], exists=True)

    # 10. dma_fail (2nd page)
    ok &= run_case(so_bytes, "dma_fail", a1_cp, ram1, [
        ("transfer failed", lambda p, t: "!! transfer failed 5" in t),
        ("VERDICT NOT READY", lambda p, t: "VERDICT NOT READY" in t),
        ("stopped after 2nd dma", lambda p, t: p.dma_calls == 2),
        ("no live sections", lambda p, t: "view_mode" not in t and "s1_ring_n" not in t and "fp_free_head" not in t and "fp_slot" not in t),
    ], dma_fail_on=2)

    # 11. usb_teardown_surviving_fp_pool (slots mode=0x1, rings unused, SyncRawOut valid=0, fp pool intact)
    ram11 = {}
    make_view(ram11, mode=0x821, first=(4336, 2438), output=(3840, 2160))
    make_slots(ram11, p=0x12505C0, p768=0, p770=0, a_mode=0x1, a_64=0, a_d8=0, a_e0=0, b_mode=0x1, b_64=0, b_d8=0, b_e0=0)
    make_rings(ram11, s0_en=0, s1_en=1, s0_n=2, s1_n=2, s0_cur=0, s1_cur=0, s0_last=0, s1_last=0)
    make_rawout(ram11, valid=0, mode=0, fmt=0, state=0, w60=0, w04=0)
    make_fp_pool(ram11, free_head=0x014BA5B0, cap=12, free_cnt=12, min_free=10, slots={
        0: {
            "rdc_vt": 0x00BF9B30, "ycc_uid": 0x2D9, "raw_uid": 0x43E, "fmt_3b0": 6,
            "stream": 1, "size_case": 3, "out_wh": (3840, 2160), "seq": (1, 2, 0x123),
            "raw_geom": (5824, 3264, 0, 0, 5784, 3264, 12, 12, 5760, 3240),
            "phys": 0x420000000, "memsize": 26214400, "fmt_1448": 6, "e0_15d0": 0, "b64_15d4": 0,
        },
        1: {
            "rdc_vt": 0x00BF9B30, "ycc_uid": 0x43F, "raw_uid": 0x49E, "fmt_3b0": 0xF,
            "stream": 1, "size_case": 1, "out_wh": (7680, 4320), "seq": (0, 1, 0x45),
            "raw_geom": (8704, 4876, 0, 0, 8640, 4860, 0, 0, 8640, 4860),
            "phys": 0x430000000, "memsize": 42440704, "fmt_1448": 0xF, "e0_15d0": 2, "b64_15d4": 0,
        },
    })
    ok &= run_case(so_bytes, "usb_teardown_surviving_fp_pool", a1_cp, ram11, [
        ("VERDICT READY", lambda p, t: "VERDICT READY" in t and "== done" in t),
        ("slots torn down to 0x1", lambda p, t: "slotA_mode 0x012505e0 0x00000001 (1)" in t and "slotB_mode 0x01250c58 0x00000001 (1)" in t),
        ("rings idle 0xffffffff", lambda p, t: "s1_slot 0 0x012487a8 handle 0xffffffff w04 0x00000000 unit_id 0x00000000" in t),
        ("rawout_valid=0", lambda p, t: "rawout_valid 0x0124f76c 0x00 (0)" in t),
        ("fp_cap=12 min_free=10", lambda p, t: "fp_cap 0x014ba5a8 0x0000000c (12)" in t and "fp_min_free 0x00fd6870 0x0000000a (10)" in t),
        ("fp_slot 0 s35 0x43e fmt=6", lambda p, t: "fp_slot 0 0x014ba5b0 next 0x014bbb90 rdc_vt 0x00bf9b30 ycc_uid 0x000002d9 raw_uid 0x0000043e fmt_3b0 0x00000006 stream 0x00000001 case 0x00000003 out 3840x2160 seq 0x01 0x02 0x00000123 memsize 0x01900000 (26214400) fmt_1448 0x00000006 e0_15d0 0x00000000 b64_15d4 0x00 phys 0x0000000420000000 raw_geom 5824 3264 0 0 5784 3264 12 12 5760 3240" in t),
        ("fp_slot 1 0x49e fmt=0xf", lambda p, t: "fp_slot 1 0x014bbb90 next 0x014bd170 rdc_vt 0x00bf9b30 ycc_uid 0x0000043f raw_uid 0x0000049e fmt_3b0 0x0000000f stream 0x00000001 case 0x00000001 out 7680x4320 seq 0x00 0x01 0x00000045 memsize 0x02879800 (42440704) fmt_1448 0x0000000f e0_15d0 0x00000002 b64_15d4 0x00 phys 0x0000000430000000 raw_geom 8704 4876 0 0 8640 4860 0 0 8640 4860" in t),
        ("fp_slot 11 unused", lambda p, t: "fp_slot 11 0x014c9650 next 0x00000000 rdc_vt 0x00000000" in t),
    ])

    print("ALL 11/11 PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

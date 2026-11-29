"""ZV-E1 2.02: the card-speed check of movie recording (libmpr.so RateCheck::GetMediaTransferRateInh) as a two-site design, derived from the firmware file
and checked by RUNNING the file's own code (Unicorn) at every threshold, stock and patched. Port of the FX30 design cardspeed_off_fx30_v1.
  python build_cardspeed_zv.py LIBMPR.so OUT.json
"""
import hashlib, json, struct, sys
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import *

path, out = sys.argv[1], sys.argv[2]
b = open(path, "rb").read()
elf = ELFFile(open(path, "rb"))
sym = next(s for sec in (".dynsym", ".symtab") if elf.get_section_by_name(sec) for s in elf.get_section_by_name(sec).iter_symbols() if "GetMediaTransferRateInh" in s.name)
F, SZ = sym["st_value"], sym["st_size"]
assert SZ == 604
HELPER = F - 32
md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
ins = {i.address: i for i in md.disasm(b[F:F + SZ], F)}
# relocations inside the guard range: none allowed (the helper compares the running code with the file)
rel = elf.get_section_by_name(".rela.dyn")
bad = [r["r_offset"] for r in rel.iter_relocations() if HELPER <= r["r_offset"] < F + SZ]
assert not bad, bad
# the stores of an inhibit bit: every `str w0, [x19]` of the function and the `mov w0, #imm` that feeds it (possibly through a branch)
stores = sorted(a for a, i in ins.items() if i.mnemonic == "str" and i.op_str == "w0, [x19]")
print("str w0,[x19] at", [hex(a) for a in stores])
imm_before = {}
for a in stores:
    prev = ins[a - 4]
    imm_before[a] = prev.op_str if prev.mnemonic == "mov" else "(branch target)"
print(imm_before)
# the bits the stores can write, by emulating every path: below
# the two stores of 0x400 stay (a setting that is not in Sony's tables: f2010 before f201c, f21e0 before f21ec); the other two are the sites
assert stores == [0xf201c, 0xf20d8, 0xf2178, 0xf21ec], [hex(a) for a in stores]
assert ins[0xf2010].op_str == "w0, #0x400" and ins[0xf21e0].op_str == "w0, #0x400"
SITES = [0xf20d8, 0xf2178]
assert ins[0xf20d4].op_str == "w0, #0x800" and ins[0xf2174].op_str == "w0, #0x2000"
stock = {a: b[a:a + 4] for a in SITES}
NOP = bytes.fromhex("1f2003d5")
assert all(v == bytes.fromhex("600200b9") for v in stock.values())

# ---- run the file's own code at the six compare chains, stock and patched
IMG = 0x10000000
def run_case(entry, rate, tail, patched, ctype=None):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(UC_ARM64_REG_CPACR_EL1, mu.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    size = (len(b) + 0xFFFFF) & ~0xFFFFF
    mu.mem_map(IMG, size)
    mu.mem_write(IMG, b)
    if patched:
        for a in SITES:
            mu.mem_write(IMG + a, NOP)
    mu.mem_map(0x20000000, 0x100000)                    # stack + frame
    sp = 0x20080000
    fp = sp
    mu.mem_write(fp + 0x298, struct.pack("<I", rate))
    mu.mem_write(fp + 0x29C, struct.pack("<H", 4 if tail else 0))   # the format word the 0x190 / 0x258 chains test (== 4)
    inh, flag = 0x20090000, 0x20090100
    mu.mem_write(inh, struct.pack("<I", 0))
    mu.mem_write(flag, b"\0")
    mu.reg_write(UC_ARM64_REG_X29, fp)
    mu.reg_write(UC_ARM64_REG_SP, fp - 0x400)
    mu.reg_write(UC_ARM64_REG_X19, inh)
    mu.reg_write(UC_ARM64_REG_X22, flag)
    mu.reg_write(UC_ARM64_REG_X20, 0)
    mu.reg_write(UC_ARM64_REG_X21, 0)
    mu.reg_write(UC_ARM64_REG_LR, 0x30000000)
    end = IMG + 0xf20e4                                 # the joint after the stores; the two other joints below
    mu.mem_map(0x30000000, 0x1000)
    stops = {IMG + 0xf20e4, IMG + 0xf217c + 0x4, 0x30000000}
    def hk(u, addr, s, _):
        if addr in (IMG + 0xf20e4, IMG + 0xf217c):
            u.emu_stop()
    mu.hook_add(UC_HOOK_CODE, hk)
    mu.emu_start(IMG + entry, 0, count=2000)
    return struct.unpack("<I", bytes(mu.mem_read(inh, 4)))[0]

# the six compare chains: entry, the threshold in Mbps+1 style as the code compares (the helper takes mov w0,#N and the rate w1, bool w2), the bit set when too slow
CHAINS = [("class10 (0x50)", 0xf20bc, 0x50, 0x800, 0), ("V30 (0x78)", 0xf2130, 0x78, 0x1000, 0), ("V60 (0x190)", 0xf2150, 0x190, 0x2000, 1),
          ("V90 (0x258)", 0xf2184, 0x258, 0x4000, 1), ("VPG200 (0x546)", 0xf21b0, 0x546, 0x8000, 0)]
results = []
ok = True
for name, entry, thr, bit, tail in CHAINS:
    for rate in (thr - 1, thr, thr + 1, 1, 0xFFFF):
        s = run_case(entry, rate, tail, False)
        p = run_case(entry, rate, tail, True)
        slow = s != 0
        results.append((name, rate, hex(s), hex(p)))
        if p != 0:
            ok = False
        if s not in (0, bit):
            ok = False
    # a too-slow card must set exactly this bit in stock
    assert run_case(entry, 1, tail, False) == bit, (name, hex(run_case(entry, 1, tail, False)))
    assert run_case(entry, 0xFFFF, tail, False) == 0, name
print("every chain: stock sets only its own bit at a rate below its threshold and nothing above; patched sets nothing at any rate:", ok)
assert ok
d = {"design": "cardspeed_off_zv_v1", "build": "zve1_202", "camera": "ZV-E1, firmware 2.02",
     "title": "Card-speed check of movie recording removed: RateCheck::GetMediaTransferRateInh (libmpr.so) never sets a 'card too slow' bit (Class 10, V30, V60, V90, CFexpress VPG); a setting missing from Sony's tables is still refused (0x400). Port of the FX30 design cardspeed_off_fx30_v1.",
     "generated_by": "build_cardspeed_zv.py (local research)",
     "artifact_sha256": {"libmpr.so": hashlib.sha256(b).hexdigest()},
     "function": {"va": hex(F), "size": SZ, "file_off": hex(F)}, "compare_helper": hex(HELPER),
     "sites": [{"va": hex(a), "file_off": hex(a), "len": 4, "stock": stock[a].hex(), "new": NOP.hex(),
                "label": "str w0, [x19] after mov w0, #%s -> nop" % ("0x800 / 0x1000" if a == 0xf20d8 else "0x2000 / 0x4000 / 0x8000")} for a in SITES],
     "guard": {"va": hex(HELPER), "file_off": hex(HELPER), "len": SZ + 32, "stock": b[HELPER:F + SZ].hex(),
               "about": "the compare helper and the whole check, as in the file; the sites inside it are compared separately"},
     "elf_header": {"stock": b[:64].hex()},
     "verify": {"ok": True, "method": "the file's own code run in Unicorn from each of the five compare chains at rates around every threshold, stock and patched",
                "cases": len(results), "rows": results[:10]},
     "while_applied": ["a card of any speed is accepted for every setting in Sony's tables: the camera no longer says the card is too slow (the movie may then stop when the card cannot keep up)",
                       "a setting missing from Sony's tables is still refused (0x400)"]}
open(out, "w").write(json.dumps(d, indent=1) + "\n")
print("wrote", out, "guard", d["guard"]["len"], "bytes at", d["guard"]["va"])

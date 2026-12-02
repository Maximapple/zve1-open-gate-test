"""Emulation of bkclamp3_zv_v1 (Unicorn, the REAL appFw.so 2.02 code: the PLT stub of Backup_write 0x17deab0, the tail of the Backup thread 0x347925c..0x347926c and the wrapper 0x34792ac, with the design's island
and hook word; the behaviour is that of bkclamp2, the SLOTS moved to 0x9691df0 / 0x9691df8 and five exclusion guards were added):
  python -I -B emu_bkw3.py APPFW built/bkclamp3_zv_v1.json
The image is mapped at three different library bases (0, 0x7f60c49000 = the camera's, 0x7f60c4a000), so the island's position-independent arithmetic (the library base found with `adr`) is exercised.
  * STUB LEVEL: the REAL stub runs from its first word to the target of its `br x17`. A STOCK machine and a PATCHED machine get the same inputs (BKID in the two Log Shooting banks, neighbours, other BKIDs; payload low bytes
    0, 1, 2, 3, 4, 0xff with junk in bytes 1..7 (the camera showed 0x203: a stale byte 1); the return address = the request worker's (base + 0x2faa864), the Backup thread's (base + 0x3479270) or another one; x2 aligned
    or null; random x3..x13) and are compared at the marker: EVERY register except x14..x17 and x2 equal; the whole memory (GOT pages, stack, heap incl. the payload buffer and the global scratch page) is identical except
    the 16-byte slot block 0x9691df0..0x9691e00; exactly ONE memory write (8 bytes into the slot) when it clamps and NONE otherwise; it clamps exactly when BKID is 0x02cf1018 / 0x02cf1019, x2 is not null, the payload
    LOW BYTE is 2 or 3 and the return address is one of the two known callers; then x2 points at the slot of that caller (A = worker, B = thread), which holds the original 8 bytes with the low byte replaced by 1.
  * THREAD LEVEL / WRAPPER LEVEL: the REAL tail of the Backup thread / the REAL wrapper with the camera's payload 03 02 00 .. in the global scratch buffer: the original buffers keep the 3, the Backup receives the slot.
  * NEW (task BK3): (a) CO-RESIDENCE: the rest of the RAM page (0x9691f00..0x9692000: where the recorders eirec / monrec / pret / ftptrace / ... write, and 0x9691db8..0x9691df0 / 0x9691e00..0x9691f00) is filled with random
    junk, then a clamp runs: the junk is byte-identical afterwards and the clamp result is the same (a recorder living in the page tail can neither disturb the slots nor be disturbed); (b) EXCLUSION: the design's
    header carries a guard over each hook word of bkrec (0x353eda0) and ceitrace2 (0x3397128, 0x3397138, 0x2754d74, 0x275558c) with the stock bytes of the file, and applying bkrec's / ceitrace2's own patches to a copy of
    the image makes at least one guard mismatch (= the check of bkclamp3 refuses while they are applied); (c) the slot block is exactly the 4th entry of the ring, inside the dumpm range ct2_ring.
  * negative tests: islands with a deliberate fault are caught by the same comparisons."""
import json
import random
import struct
import sys
from pathlib import Path
from unicorn import UcError, Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn import arm64_const as A
z = Path(sys.argv[1]).read_bytes()
design = json.loads(Path(sys.argv[2]).read_text())
NAME = design["design"]
assert NAME == "bkclamp3_zv_v1", NAME
CLAMP = True                                             # the recorder (bkwrec2) lives in research/bkw2; this file only emulates the clamp
STUB, THREAD_TAIL, WRAPPER = 0x17DEAB0, 0x347925C, 0x34792AC
WORKER_RET, THREAD_RET = 0x2FAA864, 0x3479270
WIN = int(design["window"][0], 16)
RING = (0x9691DF0, 0x9691E00)                            # the two slots: the 4th entry of the bkrec / ceitrace2 ring 0x9691db8..0x9691e00
SLOT_A, SLOT_B = 0x9691DF0, 0x9691DF8
RAMPG = 0x9691000
GOTPG = 0x567D000
GOT_SLOT = 0x567DD18
MARK = 0x567E000
GLOB = 0x862F000                                         # the page of the request worker's global scratch buffer 0x862f358
STACK_BASE, STACK_TOP = 0x70000000, 0x70008000
HEAP, HEAP_END = 0x70100000, 0x70110000
BASES = (0, 0x7F60C49000, 0x7F60C4A000)
IMG = min(len(z), 0x4B0A8F8)
BKA, BKB = 0x02CF1018, 0x02CF1019
X = lambda n: getattr(A, "UC_ARM64_REG_X%d" % n)
ok = [0, 0]
def check(c, t):
    ok[0 if c else 1] += 1
    print(("PASS  " if c else "FAIL  ") + t, flush=True)
def machine(base, patched, mutate=None):
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    m.mem_map(base, 0x4B0B000)
    m.mem_write(base, z[:IMG])
    if patched:
        for p in design["patches"]:
            m.mem_write(base + int(p["va"], 16), bytes.fromhex(p["new"]))
        if mutate:
            mutate(m, base)
    m.mem_map(base + GOTPG, 0x2000)
    m.mem_map(base + RAMPG, 0x1000)
    m.mem_map(base + GLOB, 0x1000)
    m.mem_map(STACK_BASE, 0x10000)
    m.mem_map(HEAP, HEAP_END - HEAP)
    m.mem_write(base + GOT_SLOT, struct.pack("<Q", base + MARK))
    return m
def images(m, base):
    return [bytes(m.mem_read(base + GOTPG, 0x2000)), bytes(m.mem_read(STACK_BASE, 0x10000)), bytes(m.mem_read(HEAP, HEAP_END - HEAP)), bytes(m.mem_read(base + GLOB, 0x1000))]
def ram_image(m, base):
    return bytes(m.mem_read(base + RAMPG, 0x1000))
def block(m, base):
    return bytes(m.mem_read(base + RING[0], RING[1] - RING[0]))
def run(m, base, start, regs, stop=MARK):
    writes, n = [], [0]
    for i in range(31):
        m.reg_write(X(i), 0)
    for k, v in regs.items():
        m.reg_write(X(k), v)
    m.reg_write(A.UC_ARM64_REG_SP, STACK_TOP - 0x100)
    def code(uc, addr, size, _):
        n[0] += 1
    h1 = m.hook_add(UC_HOOK_CODE, code)
    h2 = m.hook_add(UC_HOOK_MEM_WRITE, lambda uc, access, addr, size, value, _: writes.append((addr, size)))
    try:
        m.emu_start(base + start, base + stop, count=4000)
    finally:
        for h in (h1, h2):
            m.hook_del(h)
    return [m.reg_read(X(i)) for i in range(31)], writes, n[0]
def u32(b, o=0):
    return struct.unpack_from("<I", b, o)[0]
PAY = HEAP + 0x100                                      # the payload buffer of the stub-level cases
GBUF = 0x358                                            # offset of the global scratch buffer inside GLOB
FRAME = STACK_TOP - 0x400                               # x29 of the thread-level cases
LR_KINDS = ("worker", "thread", "other")
def lr_of(base, kind, rnd):
    return {"worker": base + WORKER_RET, "thread": base + THREAD_RET, "other": base + rnd.randrange(0x1000, 0x4B00000, 4) & ~3}[kind]
def stub_case(base, bkid, low, lrk, rnd, null=False, mutate=None, stale=None, level="stub", payload=None):
    res = {}
    regs0 = {k: rnd.getrandbits(64) for k in range(3, 14)}
    lr = lr_of(base, lrk, rnd)
    if payload is None:
        payload = bytes([low]) + bytes(rnd.getrandbits(8) for _ in range(7))
    for patched in (False, True):
        m = machine(base, patched, mutate)
        if stale is not None and patched:
            m.mem_write(base + RING[0], stale)
        regs = dict(regs0)
        if level == "stub":
            m.mem_write(PAY, payload)
            regs[0], regs[1], regs[2], regs[30] = bkid >> 16, bkid, 0 if null else PAY, lr
            start, where = STUB, PAY
        elif level == "thread":
            m.mem_write(FRAME + 0x30, struct.pack("<II", bkid, 0x1234) + payload)
            regs[29] = FRAME
            start, where = THREAD_TAIL, FRAME + 0x38
            lr = base + THREAD_RET
        else:
            m.mem_write(base + GLOB + GBUF, payload)
            regs[0], regs[1] = bkid, base + GLOB + GBUF
            regs[30] = base + WORKER_RET
            lr = base + WORKER_RET
            start, where = WRAPPER, base + GLOB + GBUF
        pre = images(m, base) + [ram_image(m, base)]
        try:
            r, w, n = run(m, base, start, regs)
            err = None
        except UcError as e:
            r, w, n, err = None, [], 0, str(e)
        post = images(m, base) + [ram_image(m, base)]
        res[patched] = dict(r=r, w=w, n=n, err=err, post=post, pre=pre, m=m, lr=lr, regs=regs, where=where, payload=payload)
    return res
def same_except(a, b, ex):
    return all(a[i] == b[i] for i in range(31) if i not in ex)
def evaluate(base, cases, label, mutate=None, level="stub"):
    rnd = random.Random(0xB1D + base % 997)
    problems = []
    for (bkid, low, lrk, null) in cases:
        stale = bytes(rnd.getrandbits(8) for _ in range(RING[1] - RING[0]))                      # the slots / the recorder start from random stale RAM
        res = stub_case(base, bkid, low, lrk, rnd, null, mutate, stale=stale, level=level)
        s, p = res[False], res[True]
        tag = "%s bkid %#x low %#x lr %s%s" % (label, bkid, low, lrk, " null" if null else "")
        if s["err"]:
            problems.append("stock run failed: " + s["err"])
            continue
        if p["err"]:
            problems.append("%s: the patched run raised %s" % (tag, p["err"]))
            continue
        lrk_eff = {"stub": lrk, "thread": "thread", "wrapper": "worker"}[level]
        hit = bkid in (BKA, BKB) and not (null and level == "stub")
        if CLAMP:
            clamp_expected = hit and low in (2, 3) and lrk_eff in ("worker", "thread")
            ex = {14, 15, 16, 17} | ({2} if clamp_expected else set())
            if not same_except(s["r"], p["r"], ex - {16, 17}):
                problems.append("%s: registers differ: %s" % (tag, [i for i in range(31) if i not in ex - {16, 17} and s["r"][i] != p["r"][i]]))
            wr = [(a, sz) for a, sz in p["w"] if not (base + RING[0] <= a < base + RING[1])]
            if wr:
                problems.append("%s: writes outside the slot block: %s" % (tag, [hex(a) for a, _ in wr][:3]))
            if s["post"][:4] != p["post"][:4]:
                problems.append("%s: GOT / stack / heap / global page differ from stock (the original buffers must never be written)" % tag)
            off = RING[0] - RAMPG
            rs, rp = s["post"][4], p["post"][4]
            if rs[:off] != rp[:off] or rs[off + 16:] != rp[off + 16:]:
                problems.append("%s: the RAM page differs outside the slot block" % tag)
            if clamp_expected:
                slot = SLOT_A if lrk_eff == "worker" else SLOT_B
                want = bytearray(p["payload"][:8])
                want[0] = 1
                if p["r"][2] != base + slot:
                    problems.append("%s: x2 = %#x, want the slot %#x" % (tag, p["r"][2], base + slot))
                got = bytes(p["m"].mem_read(base + slot, 8))
                if got != bytes(want):
                    problems.append("%s: the slot reads %s, want %s" % (tag, got.hex(), bytes(want).hex()))
                if len(p["w"]) != 1 or p["w"][0] != (base + slot, 8):
                    problems.append("%s: the patched run's writes are %s, want exactly one 8-byte write into the slot" % (tag, [(hex(a), sz) for a, sz in p["w"]]))
                if bytes(p["m"].mem_read(p["where"], 8)) != p["payload"][:8] and level != "thread":
                    problems.append("%s: the original buffer changed" % tag)
            else:
                if p["r"][2] != s["r"][2]:
                    problems.append("%s: x2 changed although no clamp is expected" % tag)
                if p["w"]:
                    problems.append("%s: the patched run wrote memory %s" % (tag, [(hex(a), sz) for a, sz in p["w"]][:3]))
                if p["post"][4] != p["pre"][4]:
                    problems.append("%s: the RAM page changed although no clamp is expected" % tag)
    return problems
BKIDS = [BKA, BKB, BKA - 1, BKB + 1, 0x02CF0332, 0x02CF1018 ^ 0x80000000, 0x010704FD, 0, 0xFFFFFFFF, 0x02CF1017, 0x02CF101A]
LOWS = [0, 1, 2, 3, 4, 0xFF, 0x82]
CASES = [(b, v, k, False) for b in BKIDS for v in LOWS for k in LR_KINDS] + [(BKA, 3, "worker", True), (BKB, 2, "thread", True), (0x02CF0332, 3, "worker", True), (BKA, 3, "other", True)]
def must_catch(label, mutate, level="stub", cases=None):
    pr = []
    for base in BASES[:2]:
        try:
            pr += evaluate(base, cases or CASES, label, mutate, level=level)
        except Exception as e:
            pr.append("exception: %s" % e)
    check(len(pr) > 0, "negative test caught: %s (%s)" % (label, pr[0][:110] if pr else "NOT CAUGHT"))
def word(i, w):
    def f(m, base):
        m.mem_write(base + WIN + 4 * i, struct.pack("<I", w))
    return f
NOP = 0xD503201F
for base in BASES:
    pr = evaluate(base, CASES, "stub", level="stub")
    check(not pr, "stub level, base %#x: %d cases (stock vs patched; %s)" % (base, len(CASES), "clamp: one 8-byte write into the private slot or none, x2 only for BKID 0x02cf1018 / 9, low byte 2 or 3, known caller" if CLAMP else "recorder: block only, total + 1, one entry per Log Shooting call") + ("" if not pr else " -> " + pr[0]))
tcases = [(b, v, "thread", False) for b in (BKA, BKB, 0x02CF0332, 0x02CF1017) for v in (0, 1, 2, 3, 4, 0x82)]
wcases = [(b, v, "worker", False) for b in (BKA, BKB, 0x02CF0332, 0x02CF1017) for v in (0, 1, 2, 3, 4, 0x82)]
for base in BASES[:2]:
    pr = evaluate(base, tcases, "thread", level="thread")
    check(not pr, "THREAD level (real tail of the Backup thread), base %#x: %d cases%s" % (base, len(tcases), "" if not pr else " -> " + pr[0]))
    pr = evaluate(base, wcases, "wrapper", level="wrapper")
    check(not pr, "WRAPPER level (real wrapper 0x34792ac, payload in the global scratch buffer 0x862f358), base %#x: %d cases%s" % (base, len(wcases), "" if not pr else " -> " + pr[0]))
base = BASES[1]
rnd = random.Random(7)
camera = bytes([3, 2, 0, 0, 0, 0, 0, 0])                                           # the payload the camera showed: 0x203 in its low word
res = stub_case(base, BKA, 3, "worker", rnd, level="wrapper", payload=camera)
s, p = res[False], res[True]
glob_s, glob_p = bytes(s["m"].mem_read(base + GLOB + GBUF, 8)), bytes(p["m"].mem_read(base + GLOB + GBUF, 8))
check(glob_s == glob_p == camera, "wrapper level, the camera's payload 03 02 00 ..: the global scratch buffer still holds it after the run (never written)")
check(p["r"][0] == BKA >> 16 and p["r"][1] == BKA, "wrapper level: the Backup is called with w0 = 0x%x, w1 = 0x%x as in stock" % (BKA >> 16, BKA))
if CLAMP:
    check(p["r"][2] == base + SLOT_A and bytes(p["m"].mem_read(p["r"][2], 8)) == bytes([1, 2, 0, 0, 0, 0, 0, 0]), "wrapper level: the Backup receives slot A = 01 02 00 .. (the low byte 1, the stale upper bytes as they were)")
    res = stub_case(base, BKA, 3, "thread", rnd, level="thread")
    s, p = res[False], res[True]
    fs, fp = bytes(s["m"].mem_read(FRAME + 0x30, 16)), bytes(p["m"].mem_read(FRAME + 0x30, 16))
    check(fs == fp and fp[8] == 3, "thread level: the thread's frame copy of the request still holds 3 after the run")
    check(p["r"][2] == base + SLOT_B and bytes(p["m"].mem_read(p["r"][2], 1)) == b"\x01", "thread level: the Backup receives slot B, whose low byte is 1")
    # both slots are independent: a thread call does not disturb slot A and the other way round
    m = machine(base, True)
    m.mem_write(base + GLOB + GBUF, camera)
    run(m, base, WRAPPER, {0: BKA, 1: base + GLOB + GBUF, 30: base + WORKER_RET})
    a1 = bytes(m.mem_read(base + SLOT_A, 8))
    m.mem_write(FRAME + 0x30, struct.pack("<II", BKA, 0x1234) + bytes([2, 9, 9, 9, 9, 9, 9, 9]))
    run(m, base, THREAD_TAIL, {29: FRAME})
    check(bytes(m.mem_read(base + SLOT_A, 8)) == a1 and bytes(m.mem_read(base + SLOT_B, 8)) == bytes([1, 9, 9, 9, 9, 9, 9, 9]), "the two slots are independent: a Backup-thread call leaves slot A (worker) untouched and fills slot B")
base = BASES[1]
cs = {}
for hit in (False, True):
    rs = stub_case(base, BKA if hit else 0x02CF0332, 3, "worker", random.Random(1))
    cs[hit] = (rs[False]["n"], rs[True]["n"])
check(cs[False][0] == 4, "the stock stub is 4 instructions (adrp / ldr / add / br)")
print("      cost: stock stub %d instructions; patched: other BKID %d, Log Shooting %d" % (cs[False][0], cs[False][1], cs[True][1]))
# ---- negative tests
if CLAMP:
    must_catch("replay of the stub's first word dropped", word(34, NOP))
    must_catch("the BKID filter dropped (clamps every BKID)", word(4, NOP))
    must_catch("also clamps the low byte 1 (the test is value - 1)", word(7, 0x51000400 | (14 << 5) | 14))
    must_catch("writes 1 into the live buffer instead of redirecting x2", word(32, 0xF9000000 | (2 << 5) | 14))
    must_catch("uses x13 as scratch", word(6, 0x39400000 | (2 << 5) | 13))
    must_catch("null payload pointer not guarded", word(5, NOP))
    must_catch("no caller filter (every caller is clamped)", word(22, NOP))
    must_catch("the low byte is not set to 1 (orr dropped)", word(31, NOP))
    must_catch("the low byte is not cleared first (lsl dropped)", word(30, NOP))
    must_catch("slot B used for the worker", word(27, 0x91000000 | (SLOT_B - RAMPG << 10) | (16 << 5) | 16))
    must_catch("compares the whole word, not the low byte (ldr w14 instead of ldrb)", word(6, 0xB9400000 | (2 << 5) | 14))
    must_catch("the library base is not subtracted", word(13, NOP))
    must_catch("x2 is not redirected", word(33, NOP))
# ---- NEW (task BK3)
import re
ROOT = Path(__file__).resolve().parents[4]
# (a) CO-RESIDENCE: junk everywhere in the RAM page (where eirec / monrec / pret / ftptrace / bkrec / cineei2 keep their data): untouched by a clamp, the clamp result unchanged
rj = random.Random(1234)
for base in BASES:
    m = machine(base, True)
    junk = bytes(rj.getrandbits(8) for _ in range(0x1000))
    m.mem_write(base + RAMPG, junk)
    m.mem_write(base + GLOB + GBUF, camera)
    run(m, base, WRAPPER, {0: BKA, 1: base + GLOB + GBUF, 30: base + WORKER_RET})
    want = bytearray(junk)
    want[SLOT_A - RAMPG:SLOT_A - RAMPG + 8] = bytes([1, 2, 0, 0, 0, 0, 0, 0])
    check(bytes(m.mem_read(base + RAMPG, 0x1000)) == bytes(want), "co-residence, base %#x: random junk in the whole RAM page (page tail 0x9691f00.., cineei2 undo area, bkrec ring head): after a worker clamp only slot A changed (01 02 00 ..)" % base)
    m.mem_write(FRAME + 0x30, struct.pack("<II", BKB, 0x1234) + bytes([2, 7, 7, 7, 7, 7, 7, 7]))
    run(m, base, THREAD_TAIL, {29: FRAME})
    want[SLOT_B - RAMPG:SLOT_B - RAMPG + 8] = bytes([1, 7, 7, 7, 7, 7, 7, 7])
    check(bytes(m.mem_read(base + RAMPG, 0x1000)) == bytes(want), "co-residence, base %#x: then a Backup-thread clamp (bank B): only slot B changed more" % base)
# (b) EXCLUSION: guards over the hook words of bkrec and ceitrace2 in the header (stock bytes of the file); their patches make the check refuse
HDR = next((c for c in (Path(sys.argv[2]).with_name("expected_pb_bkclamp3_zv_v1.h"), ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_pb_bkclamp3_zv_v1.h", Path(__file__).resolve().parent / "built/expected_pb_bkclamp3_zv_v1.h") if c.exists()), None)
assert HDR is not None, "expected_pb_bkclamp3_zv_v1.h not found next to the design json, in the kit's helper folder or in bkw3/built"
guards = {}
for mt in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), (\d+), \{ ([^}]*) \}, \{ ([^}]*) \} \}", HDR.read_text()):
    if mt.group(3) == "0":
        guards[int(mt.group(1), 16)] = bytes(int(x, 16) for x in mt.group(4).split(",") if x.strip())
EXCL = {0x353EDA0: "bkrec", 0x3397128: "ceitrace2", 0x3397138: "ceitrace2", 0x2754D74: "ceitrace2", 0x275558C: "ceitrace2"}
check(all(a in guards and guards[a] == z[a:a + 4] for a in EXCL), "exclusion guards: the header carries a guard with the file's stock bytes over each of the %d hook words of bkrec and ceitrace2" % len(EXCL))
own = bytearray(z)
for pt in design["patches"]:
    own[int(pt["va"], 16):int(pt["va"], 16) + len(bytes.fromhex(pt["new"]))] = bytes.fromhex(pt["new"])
check(all(bytes(own[a:a + len(b)]) == b for a, b in guards.items() if a != STUB), "no guard (%d of them) is changed by the design's own patches: the check after the apply says 'applied'" % len(guards))
DD = ROOT / "windows/tools/modding/designs"
for other in ("bkrec_zv_v1", "ceitrace2_zv_v1"):
    if not (DD / (other + ".json")).exists():
        print("      NOTE: %s.json is not installed in this tree: the refusal pair was NOT checked" % other)
        continue
    od = json.loads((DD / (other + ".json")).read_text())
    img = bytearray(z)
    for pt in od["patches"]:
        img[int(pt["va"], 16):int(pt["va"], 16) + len(bytes.fromhex(pt["new"]))] = bytes.fromhex(pt["new"])
    bad = sorted(a for a, b in guards.items() if bytes(img[a:a + len(b)]) != b)
    check(bool(bad) and all(EXCL.get(a) == other.split("_")[0] for a in bad), "exclusion: with %s applied %d of bkclamp3's guards mismatch (%s): its check refuses" % (other, len(bad), ", ".join(hex(a) for a in bad)))
# (c) the slot block = the 4th ring entry of bkrec / ceitrace2, inside the dumpm range ct2_ring
check(RING == (0x9691DB8 + 8 + 16 * 3, 0x9691E00) and SLOT_A == RING[0] and SLOT_B == RING[0] + 8, "the slots are the LAST 16 bytes of the ring 0x9691db8..0x9691e00 (ring header 8 bytes + 3 entries of 16 bytes below them), above the firmware .bss end 0x9691db8, below the Cine EI undo area 0x9691e00")
MR = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_zv/zv_probe_m_ranges.h"
if MR.exists():
    mm = re.search(r'"ct2_ring",\s*(0x[0-9a-fA-F]+),\s*(0x[0-9a-fA-F]+)', MR.read_text())
    check(bool(mm) and int(mm.group(1), 16) <= RING[0] and RING[1] <= int(mm.group(1), 16) + int(mm.group(2), 16), "the slots lie inside the dumpm range ct2_ring (%s, %s): readable by dumpm" % (mm.group(1) if mm else "?", mm.group(2) if mm else "?"))
else:
    print("      NOTE: zv_probe_m_ranges.h not found: dumpm coverage not checked")
print("%d passed, %d failed" % tuple(ok))
sys.exit(1 if ok[1] else 0)

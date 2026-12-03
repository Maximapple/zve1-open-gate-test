"""Design ftpbytes_zv_v1 (ZV-E1 2.02; part of the FTP settings UI stack, see macos/ftp2_stack_apply.command): clear the menu's per-item "inhibited" bytes of the FTP page.

  python gen_ftpbytes_zv.py ZVE1_APPFW DUMPI_RESULT LCDCYCLE_HEADER OUT_DIR

How the FTP page decides what is greyed (all re-derived from the file here, nothing copied):
  the leaf 0x554a130 lists 23 item objects (keys 0x270..0x286). An item's availability (object +0xa8) and every choice record's inhibit function (record +0x98) is a tiny
  function: lock, call a getter that returns a per-setting state object in appFw's .bss (0x20 bytes; the getters add up adrp + add + add lsl 12 + add), return ONE BYTE of it
  (+0x14 for an item, +0x15, +0x16 ... one per choice; items 0x278 / 0x27e have a +0xb0 function instead, reading a byte of a block at 0x821dd08). Non-zero = greyed / unavailable. They run at every draw: no cache. At start-up every such byte is 1; the engine's publish path
  (what the engine call of the earlier refresh experiments reaches) writes 0 for an id whose inhibit counter is 0 and then posts messages to the menu. A saved dump taken just after such a
  refresh shows exactly the refreshed items' bytes at 0 (the FTP Function item and its two choices) and the rest still 1; after the app restarted, all 1 again.
This writes those bytes (1 -> 0) directly, as plain bytes in the anonymous bss mapping (readcheck.c levels 19 / 20, kind 4, MP_LD), no engine call and no message. Left out on purpose: the
Connection Method object (0x276), whose choices are held by real rules (USB-LAN / tethering values). Items without such a function (0x274, 0x275, 0x278 .. 0x27e) are not touched.
Each entry is refused at apply time if the live byte is not 1 (a byte already 0 counts as already applied). Reversible by the put back library; a cold boot undoes it as well.
Not shown: that the page then looks enabled (the earlier refresh left it looking broken although the same bytes were 0: see the README note).
"""
import hashlib, json, re, struct, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dsq"))
from fwlib import Elf  # noqa: E402
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM  # noqa: E402

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
LEAF = 0x554A130
EXPECT_COUNT = 23
SKIP_OBJECTS = {0x271}                       # Connection Method (key 0x271; 0x276 is Server Setting: it was skipped by mistake until 2026-11-30)
FORCE_INCLUDE = {0x7E4C8E4}                  # item 0x270 (FTP Function): stock live byte is 1 at cold boot (dumpi was taken after a partial refresh where it was already 0)
LOCK, UNLOCK = 0x2DBA780, 0x2DBA38C


def hx(b):
    return ", ".join("0x%02x" % x for x in b.ljust(16, b"\0"))


def decode(e):
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    q = lambda va: e.rel[va] if va in e.rel else struct.unpack_from("<Q", e.b, e.off(va))[0]

    def getter_addr(g):
        regs = {}
        for i in md.disasm(e.b[e.off(g):e.off(g) + 0x30], g):
            ops = [x.strip() for x in i.op_str.split(",")]
            if i.mnemonic == "adrp":
                regs[ops[0]] = int(ops[1].lstrip("#"), 0)
            elif i.mnemonic == "add" and ops[1] in regs:
                v = int(ops[2].lstrip("#"), 0)
                if len(ops) > 3 and "lsl" in ops[3]:
                    v <<= int(ops[3].split("#")[1], 0)
                regs[ops[0]] = regs[ops[1]] + v
            if i.mnemonic == "ret":
                break
        return regs["x0"]

    def tiny(fn):
        """(byte address, getter) of a lock / getter / ldrb / unlock function, or None"""
        getter = off = None
        n = 0
        for i in md.disasm(e.b[e.off(fn):e.off(fn) + 0x60], fn):
            n += 1
            if i.mnemonic == "bl":
                t = int(i.op_str.lstrip("#"), 0)
                if t not in (LOCK, UNLOCK):
                    getter = t
            if i.mnemonic == "ldrb" and "w20" in i.op_str:
                off = int(i.op_str.split("#")[-1].rstrip("]"), 0) if "#" in i.op_str else 0
            if i.mnemonic == "ret":
                break
        return (getter_addr(getter) + off, getter) if getter and off is not None and n < 20 else None
    out = []
    cnt = e.u32(LEAF + 0x60)
    assert cnt == EXPECT_COUNT
    for k in range(cnt):
        ent = LEAF + 0x70 + 16 * k
        key = struct.unpack_from("<Q", e.b, e.off(ent))[0]
        ptr = q(ent + 8)
        if (ptr + 0xA8) in e.rel and q(ptr + 0xA8):
            t = tiny(q(ptr + 0xA8))
            if t:
                out.append(("item %#x" % key, t[0], key, q(ptr + 0xA8), t[1]))
        if (ptr + 0xB0) in e.rel and q(ptr + 0xB0) and not ((ptr + 0xA8) in e.rel and q(ptr + 0xA8)):     # no +0xa8 function: the +0xb0 one decides (vfn 354)
            t = tiny(q(ptr + 0xB0))
            if t:
                out.append(("item %#x (+0xb0)" % key, t[0], key, q(ptr + 0xB0), t[1]))
        n = e.u32(ptr + 0x54)
        arr = q(ptr + 0x58) if n else 0
        for r in range(n):
            rec = arr + 0xB8 * r
            if (rec + 0x98) in e.rel and q(rec + 0x98):
                t = tiny(q(rec + 0x98))
                if t:
                    out.append(("item %#x choice %d (option %d)" % (key, r, e.u32(rec)), t[0], key, q(rec + 0x98), t[1]))
    return out


def main(zv, dumpi, lcd_header, out_dir):
    z = Path(zv).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA
    e = Elf(zv)
    cells = []
    for l in Path(dumpi).read_text(errors="replace").splitlines():
        if l.startswith(("appdata state_cells", "appdata param_state", "appdata item_b0_state")):
            p = l.split()
            cells.append((int(p[2], 16), bytes.fromhex(p[3])))
    byte = lambda va: next((b[va - a] for a, b in cells if a <= va < a + len(b)), None)
    found = decode(e)
    entries, rows, skipped, seen = [], [], [], set()
    for name, va, key, fn, getter in found:
        cur = byte(va)
        if key in SKIP_OBJECTS or va in seen:
            skipped.append((name, hex(va), "left out (held by real rules)" if key in SKIP_OBJECTS else "shared byte"))
            continue
        seen.add(va)
        if cur != 1 and va not in FORCE_INCLUDE:
            skipped.append((name, hex(va), "live byte %s" % cur))
            continue
        entries.append((va, 1, 4, bytes([1]), bytes([0]), "%s fn %#x" % (name, fn)))
        rows.append(dict(name=name, byte=hex(va), function=hex(fn), getter=hex(getter)))
    entries.sort()
    guards = sorted({0x0, 0x1CEB80C, 0x1CEB79C, 0x1CEB72C, 0x28B1F18, 0x28B2120})
    lm = [(va, 16, 0, z[va:va + 16], b"", "code guard") for va in guards]
    head = Path(lcd_header).read_text(encoding="utf8")
    av_block = re.search(r"static const struct mp_site mp_av\[\] = \{[^\n]*\n(.*?)\n\};", head, re.S).group(0)
    avs = [int(m.group(1), 16) for m in re.finditer(r"\{ (0x[0-9a-f]+), \d+, 0, \{", av_block)]
    ends = [int(m.group(1), 16) + int(m.group(2)) for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{", av_block)]
    first = min(avs) & ~0xFFF
    span = ((max(ends) - first) + 0xFFF) & ~0xFFF
    h = ["/* Generated by gen_ftpbytes_zv.py. Do not edit. */", '#define MP_DESIGN "ftpbytes_zv_v1"', '#define MP_LIB "appFw.so"', "#define MP_LD 1", "#define MP_MAX %d" % max(96, len(entries) + 8),
         "#define MP_AV_FIRST 0x%xUL" % first, "#define MP_AV_BYTES 0x%xUL" % span, "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
         av_block, "static const struct mp_site mp_lm[] = {"]
    h += ["    { 0x%x, %d, %d, { %s }, { %s } }," % (v, n, k, hx(s), hx(c)) for v, n, k, s, c, _ in lm] + ["};", "static const struct mp_site mp_ld[] = {"]
    h += ["    { 0x%x, %d, %d, { %s }, { %s } },   /* %s */" % (v, n, k, hx(s), hx(c), nt) for v, n, k, s, c, nt in entries] + ["};", "static const u64 mp_ld_foff[] = {"] + ["    0," for _ in entries] + ["};"]
    out = Path(out_dir)
    (out / "expected_mp_ftpbytes_zv_v1.h").write_bytes(("\n".join(h) + "\n").encode("utf8"))
    (out / "ftpbytes_zv_v1.json").write_bytes((json.dumps(dict(design="ftpbytes_zv_v1", generated_by="gen_ftpbytes_zv.py", artifact_sha256={"appFw.so": ZV_SHA}, rows=rows, skipped=skipped,
        not_checked=["that FTP works end to end: the settings UI was usable on one PAL ZV-E1 (2.02) with Wi-Fi Connect on, no transfer to a server was tested", "that the page then looks enabled"]), indent=1) + "\n").encode("utf8"))
    print("ftpbytes: %d bytes (1 -> 0), %d skipped" % (len(entries), len(skipped)))
    for s in skipped:
        print("   skipped", s)


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])

# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Design (not applied anywhere): `ogfilesi2560_zv_v1`, XAVC S-I 4K at 3840x2560 on the ZV-E1 2.02, the FX3 kit's ogfilesi2560_fx3_v1 / I19
ported. Read-only on the firmware; writes only ../designs/ogfilesi2560_zv_v1.json and ../designs/ogfilesi2560_zv_v1_pokes_{avcam,libmpr}.txt.

Shape (= FX3 v1, the A7 IV's ogfilesi2560_v1): one step on top of the ZV-E1 kit's 3840x2560 state (M19 = ogfile2560_hs_s_zv_v2 applied):
  L1  libmpr g_videoParamComb row 9 (XAVC S-I 4K, AVC intra 4:2:2 10-bit): height 2160 -> 2560
  A1  descriptors #113 / #114 (25p / 23.98p, classes 13 / 14, 16,076,800 bits a picture) and #116 / #117 (25p / 23.98p, classes 18 / 19,
      10,080,256 bits a picture = the menu's 250M / 240M): height (ZV-E1 +0x78, FX3 +0x80) -> 2560
  A2  their profiles: +0x06 and +0x38 height -> 2560; +0x56 rows for the first encoder core 1072 -> 1280
--rate30 adds #112 / #115 (29.97p, classes 12 / 15); the ZV-E1 kit has no 30p sensor step, so it is off by default.
Every assumption is asserted against the ZV-E1 files (and, where it says so, against the FX3 7.02 files in fw_new/k1).
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

H = Path.home()
ZV = H / ".paradev/zve1fw/out/firmware.tar_unpacked/0700_part_image/dev"
FX = H / ".paradev/fw_new/k1/firmware.tar_unpacked/0700_part_image/dev"
OUT = Path(__file__).resolve().parent.parent / "designs"
RATE30 = "--rate30" in sys.argv
AVB = 0xFFFFFFC001000000
COMB, VPCS, DESC, DSIZE, NDESC, UNIT, CLIP = 0x2B2CF8, 0x2C72D0, 0x38F8E8, 0x88, 647, 0x38F848, 0x38D7EC
PROFILES = ((0x3A50A0, 350), (0x3BAEA0, 299))
SI, ROW = 0x18, 9
W0, H0, H1 = 3840, 2160, 2560
RF = 1280                                  # half of 2560 in whole 16-row macroblock rows (Sony: 2160 -> 1072, 1080 -> 544)
RATES = {5: "23.98p", 3: "25p", 2: "29.97p"}
FPS = {5: 24000 / 1001, 3: 25.0, 2: 30000 / 1001}


def rows_first(h):
    return (-(-h // 16) // 2) * 16


def main():
    lm, av = (ZV / "nflasha15_unpacked/lib/libmpr.so").read_bytes(), (ZV / "nflasha3_unpacked/av-cam.bin").read_bytes()
    sha = {"libmpr.so": hashlib.sha256(lm).hexdigest(), "av-cam.bin": hashlib.sha256(av).hexdigest()}
    assert sha["libmpr.so"].startswith("e45dde41291cf45d") and sha["av-cam.bin"].startswith("36b49addab28db70"), sha
    fx_av = (FX / "nflasha3_unpacked/av-cam.bin").read_bytes()
    assert hashlib.sha256(fx_av).hexdigest().startswith("0cb7e03a59b4ec3d")
    patches, picked = [], []

    def add(binary, kind, off, new, old, note):
        data = av if binary == "av-cam.bin" else lm
        assert data[off:off + len(old)] == old and old != new and len(old) == len(new) <= 16, (hex(off), note)
        patches.append({"binary": binary, "kind": kind, "file_off": hex(off), "va": hex(off + (AVB if binary == "av-cam.bin" else 0)),
                        "old": old.hex(), "new": new.hex(), "note": note, "code": False})

    # ---- libmpr: comb row 9 and the m_vpcSt intra row
    o = COMB + 0x18 * ROW
    assert struct.unpack_from("<IHH4I", lm, o) == (0, W0, H0, 1, 1, 1, 1)
    assert struct.unpack_from("<7I", lm, VPCS + 0x1C * ROW) == (0, 141561600, 3, 1, 1, 1, 1)
    add("libmpr.so", "L1-comb", o + 6, struct.pack("<H", H1), struct.pack("<H", H0),
        "g_videoParamComb row 9 (XAVC S-I 4K, AVC intra 4:2:2 10-bit): height 2160 -> 2560 (the encoder request's height)")
    # ---- av-cam tables
    assert struct.unpack_from("<4I", av, UNIT + 0x10 * 4) == struct.unpack_from("<4I", av, UNIT + 0x10 * 2) == (0x486, 0x474, 0x477, 0x47A)
    assert struct.unpack_from("<4I", av, UNIT + 0x10 * 9) == (0x664, 0x474, 0x477, 0x690)
    rows = []
    for k in range(NDESC):
        d = DESC + k * DSIZE
        f = struct.unpack_from("<7I", av, d)
        rows.append({"k": k, "o": d, "codec": f[0], "infr": f[1], "codfr": f[2], "f0c": f[3], "cls": f[4], "chroma": f[5], "bitl": f[6],
                     "key": struct.unpack_from("<I", av, d + 0x28)[0], "wh": struct.unpack_from("<HH", av, d + 0x76), "modes": struct.unpack_from("<5I", av, d + 0x40),
                     "core": av[d + 0x70], "enccd": av[d + 0x72], "depth": av[d + 0x7A], "chroma_code": av[d + 0x7B], "ctype": av[d + 0x7C], "pred": av[d + 0x7D]})
    prof = {}
    for base, n in PROFILES:
        for k in range(n):
            prof.setdefault(struct.unpack_from("<I", av, base + 0x100 * k + 0x20)[0], []).append(base + 0x100 * k)
    MF = ("codec", "infr", "codfr", "f0c", "cls", "chroma", "bitl", "wh", "modes")
    first = lambda r: next(x["k"] for x in rows if x["k"] >= 3 and all(x[f] == r[f] for f in MF))
    want = {(3, 13), (3, 18), (5, 14), (5, 19)} | ({(2, 12), (2, 15)} if RATE30 else set())
    mine = [r for r in rows if r["codec"] == SI and r["wh"] == (W0, H0) and r["infr"] == 0 and (r["codfr"], r["cls"]) in want]
    assert sorted((r["codfr"], r["cls"]) for r in mine) == sorted(want), [(r["k"], r["codfr"], r["cls"]) for r in mine]
    users = {}
    for r in rows:
        users.setdefault(r["key"], []).append(r["k"])
    for r in mine:
        assert first(r) == r["k"], r["k"]
        assert not any(x["k"] >= 3 and all(x[f] == dict(r, wh=(W0, H1))[f] for f in MF) for x in rows), "a stock row already answers 3840x2560"
        assert (r["core"], r["enccd"], r["ctype"], r["pred"], r["chroma_code"], r["depth"]) == (2, 0, 1, 0, 2, 1), r
        assert users[r["key"]] == [r["k"]] and len(prof[r["key"]]) == 1
        po = prof[r["key"]][0]
        p = av[po:po + 0x100]
        assert struct.unpack_from("<HH", p, 4) == (W0, H0) and struct.unpack_from("<II", p, 0x34) == (W0, H0) and struct.unpack_from("<HH", p, 0x8E) == (W0, H0)
        assert struct.unpack_from("<H", p, 0x4C)[0] == W0 * 3 // 2 and struct.unpack_from("<H", p, 0x56)[0] == rows_first(H0) == 1072
        assert p[0xA7] == 51 and p[0xA6] == 122 and p[0xA8] == 2
        # the same profile, byte for byte, as the FX3 7.02's (whose I19 recorded 3840x2560 S-I 4K on an FX3, issues #5 / #10)
        fxo = next(b + 0x100 * k for b, n in ((0x3AD498, 373), (0x3C4A98, 316)) for k in range(n) if struct.unpack_from("<I", fx_av, b + 0x100 * k + 0x20)[0] == r["key"])
        assert fx_av[fxo:fxo + 0x100] == p, r["key"]
        budget = struct.unpack_from("<I", p, 0x5C)[0]
        what = "descriptor #%d (XAVC S-I 4K, 4:2:2 10-bit, %s, quality class %d, key %d, UseCore 2)" % (r["k"], RATES[r["codfr"]], r["cls"], r["key"])
        add("av-cam.bin", "A1-desc", r["o"] + 0x78, struct.pack("<H", H1), struct.pack("<H", H0), what + ": height -> 2560")
        pk = "profile key %d" % r["key"]
        add("av-cam.bin", "A2-profile", po + 6, struct.pack("<H", H1), struct.pack("<H", H0), pk + ": raster height +0x06 -> 2560")
        add("av-cam.bin", "A2-profile", po + 0x38, struct.pack("<I", H1), struct.pack("<I", H0), pk + ": raster height +0x38 -> 2560")
        add("av-cam.bin", "A2-profile", po + 0x56, struct.pack("<H", RF), struct.pack("<H", 1072),
            pk + ": rows for the first encoder core +0x56: 1072 -> 1280 (half the picture in whole 16-row macroblock rows)")
        picked.append({"descriptor": r["k"], "family": "si", "format": "4:2:2 10-bit intra", "rate": RATES[r["codfr"]], "coding_rate_code": r["codfr"],
                       "input_rate": 0, "quality_class": r["cls"], "f0c": r["f0c"], "profile_key": r["key"], "pred_mode": r["pred"], "use_core": r["core"],
                       "level_byte": p[0xA7], "picture_bits": budget, "bit_rate_millions": round(budget * FPS[r["codfr"]] / 1e6, 1)})
    # sites must not touch the shared rows M19 writes (unit row 3, clip row 1) nor the generator's guards (unit row 2, clip row 5)
    for a, n in ((UNIT + 0x20, 0x20), (UNIT + 0x40, 0x10), (CLIP + 0x10, 0x10), (CLIP + 0x50, 0x10)):
        assert not any(p["binary"] == "av-cam.bin" and int(p["file_off"], 16) < a + n and a < int(p["file_off"], 16) + len(p["old"]) // 2 for p in patches)
    m19 = json.loads((H / ".paradev/worktrees/zve1-open-gate-test/check-why-its-not-05e8d01b/windows/tools/modding/designs/ogfile2560_hs_s_zv_v2.json").read_text())
    taken = {(p["binary"], int(p["file_off"], 16)) for p in m19["patches"]}
    assert not taken & {(p["binary"], int(p["file_off"], 16)) for p in patches}, "a site of M19"
    name = "ogfilesi2560_zv_v2" if RATE30 else "ogfilesi2560_zv_v1"
    design = {"design": name,
              "title": "A 3840 by 2560 file in XAVC S-I 4K (AVC intra 4:2:2 10-bit) at %s: encoder request, descriptors and profiles; one step on top "
                       "of the 3840x2560 state" % ", ".join(RATES[c] for c in sorted({r["codfr"] for r in mine}, reverse=True)),
              "generated_by": "work/xavcsi/scripts/build_ogfilesi_zv.py (port of the FX3 kit's build_ogfile_si.py / ogfilesi2560_fx3_v1)",
              "family": "si", "format": "XAVC S-I 4K (AVC intra)", "raster": [W0, H1], "build": "zve1_202",
              "goes_with": "the ZV-E1 kit's 3840x2560 state (L13, L5 or P5, L16, M19); one more level-19 step after M19, put back before M20",
              "artifact_sha256": sha,
              "summary": {b: {"sites": sum(1 for p in patches if p["binary"] == b), "bytes": sum(len(p["old"]) // 2 for p in patches if p["binary"] == b), "code_sites": 0}
                          for b in ("libmpr.so", "av-cam.bin")},
              "level": "the stock level byte 51 is kept, as the FX3's I19 (which recorded on an FX3)",
              "memory": "no unit-type site: the ZV-E1 memory function 0x218e1c gives an intra picture above 8,847,360 pixels unit type 4, whose row is "
                        "the 4K class's (0x486, 0x474, 0x477, 0x47a) in stock",
              "mp4_headers": "M19's 0x207d8c is the MP4 writer's height for combs 0, 2 AND 9 (jump table 0x2ba0e8: comb 9 -> 0x207f14 -> 0x207d84): with "
                             "M19 applied an S-I file's headers say 3840x2560; with L19 (--no-meta) 3840x2160",
              "while_applied": ["XAVC S-I 4K at the covered rates records 3840x2560; at other rates the request says 2560 rows and finds no descriptor "
                                "(on an FX3 S-I 50p froze the camera: do not use them)",
                                "the bit budget is the menu's (240M / 250M): the same bits for 19% more pixels",
                                "the card-speed gate is unchanged: Sony asks V90 for any XAVC S-I 4K on the ZV-E1"],
              "descriptors": picked, "patches": patches,
              "status": "design only; never applied to a camera; not emulated on the ZV-E1's own code beyond scripts/emu_si_zv.py"}
    OUT.mkdir(exist_ok=True)
    (OUT / (name + ".json")).write_text(json.dumps(design, indent=1) + "\n")
    for b, suf in (("av-cam.bin", "avcam"), ("libmpr.so", "libmpr")):
        (OUT / ("%s_pokes_%s.txt" % (name, suf))).write_text("".join("%s %s\n" % (p["file_off"], p["new"]) for p in patches if p["binary"] == b))
    print(name, {b: v["sites"] for b, v in design["summary"].items()})
    for x in picked:
        print("  #%d %s class %d key %d %.1f Mbps" % (x["descriptor"], x["rate"], x["quality_class"], x["profile_key"], x["bit_rate_millions"]))


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Draft BUILDS["zve1_202"] for the A7C II kit's build/build_dsqmenu_pp.py (same keys as "a7c2_201"), ZV-E1 2.02. Local research only:
nothing here has run on a camera, no design / block / helper library has been built from it.

Each field carries a status in STATUS below:
  V-emu   verified by the method AND exercised in Sony's own menu code (zv_emu_dsq_menu.py zve1_202: 19/19 checks, out/emu_zve1_202_m1_menu_emu.json)
  V       verified by the A7C II finder's method on the ZV-E1 file (the method reproduces the A7C II's documented value first)
  M       matched by code: a unique masked-instruction match of the A7C II function (zvmatch.py, 24 words) or the same call position
  I       inferred (structural / by analogy), not checked by any run
  P       proposed (a choice of ours, no firmware fact)

How to rerun the evidence: ./py menu.py; ./py menu2.py; ./py ckey.py; ./py lines.py; ./py vcallvotes.py; ./py zv_emu_dsq_menu.py zve1_202
(the control ./py zv_emu_dsq_menu.py a7c2_201 gives the A7C II's documented 19/19 with the same machine).
"""

ZVE1_202 = dict(
    camera="ZV-E1, firmware 2.02", design="dsqmenu_zv_v1", magic=0x5A515344, menu_machine="zve1_202",
    m0="out/menu.json", evidence="(not built)", menu_evidence="out/emu_zve1_202_m1_menu_emu.json",
    screen_step="lcdfill_zv_v2", exclusive_with=[], cycle="lcdcycle_zv_v1",
    rw_delta=0x10000, row_bytes=0xB8, col=13,
    option_index=0x4B18EF8, options=5267, leaf=0x54E2EA8, leaf_number=1013, dsq_group=1012,
    rows=(3095, 3096, 3097), donors=(1505, 1504, 1503, 1502, 1501, 1500), dsq_setting=0x7C3, donor_setting=0x619, donor_group=411,
    group_array=0x3A68398, group_container=0x75CA318, event_array=0x3A75618, event_pairs=560, event_container=0x75CA3D8,
    ev_on=0x21600A0, ev_off=0x21600A1, ev_none=0x20000001, ev_mid=999, ev_leaf=0x54F9E58, key_screen=(0x48B, 0xC5),
    stock_cb={0x58: 0x54818C0, 0x70: 0x1D2DCF4, 0x78: 0x1CE1584, 0x80: 0x1D4E61C, 0x88: 0x1D61AE0, 0xA8: 0x1CE14A4},
    ck=dict(table=0x3AB7550, tabs=6, group=0x3B1A578, menu_group=0x38, count=0x3B1A580, count0=4, item=0x3B1A9C4, item_bytes=0x110,
            like=0x3B1A7A4, like_index=0x3F3, index=0x3F5),
    text={"3:2": 0x200A094, "2:1": 0x21C6193, "2.39:1": 0x21C6195},
    funcs=dict(dlsym=0x17DE7C0, system_mode=0x28A6740, vdf_layout=0x33A3558, sony_get=0x1CE1584, sony_commit=0x1D61AE0),
    calls=dict(lock_ctor=0x2DBA780, dsq_word=0x28B3FA8, value_of=0x1CADC1C, sm_offset=0xCED0, vdf_detail=0x33CD25C, sony_apply=0x26F49B4),
    dsq_shown=False, pool_h="build/dsqmenu_pp/pool_zve1.h",
    off_alias=3095, libobj=dict(inst=0x174428, mktext=0x123A58, impl=0x2EB9A0),
    # cpapp-b.bin (load 0x108000). Two frame tables only (AfWindow 0xe9b3e0, TrackingFrame 0xe9b458): no T2 / ST2 as on the A7C II.
    cp=dict(fit=0x1F5C34, ratio=0x1F5E5C, layout=0x1F5F60, calculator=0x6BA80A, on_check=0x6CF0F0, A=0x1F5C88, B=0x1F5E90, SS=0x1F5C38,
            SF=0x1F5C9C, SJ=0x1F5E70, SJ_byte=0x1F5E73, SJ_on=0x18, SK_ins=0x1F5EA2, T=(0xE9B420, 0xE9B498),
            ST=(0xE9B408, 0xE9B480), tables=(0xE9B3E0, 0xE9B458),
            layout_window=(0x29E, 0x2E6), on_check_reads=(("ldr.w", "r1, [r0, #0x660]"), ("cmp", "r2, #0x17"))),   # ZV-E1 differs from the A7C II (ldrb r0,[r0,#1]): the vtable call at +0x660 then a search of type-0x17 records (adapted by hand, 2026-11-29)
    lines=[("A", 0x1F5C88, 1, (-2, -1, 1, 2)), ("B", 0x1F5E90, 2, (-1, 2, 3)),
           ("T0", 0xE9B420, 2, (-2, -1, 2, 3)), ("T1", 0xE9B498, 2, (-2, -1, 2, 3)),
           ("SS", 0x1F5C38, 1, (-3, -2, -1, 1)), ("SF", 0x1F5C9C, 3, (3, 4, 5, 6)), ("SK", 0x1F5EA4, 2, (-9, -1, 2, 3)),
           ("SJ", 0x1F5E70, 1, (-3, -2, -1)),
           ("ST0", 0xE9B408, 1, (-2, -1, 2, 3)), ("ST0b", 0xE9B40C, 1, (-3, -2, 1, 2)), ("ST1", 0xE9B480, 2, (2, 3, 4))],
)

# the fields the menu machine needs beyond the builder's (zv_emu_dsq_menu.BUILDS["zve1_202"])
MACHINE = dict(INIT=0x17F55BC, VTABLE=0x5453FA0, PRODUCT_INDEX=0x567F480, PRODUCT=19, LOCKS=(0x2DBA780, 0x2DBA38C), NOTIFY=0x25A02B8,
               GROUP_OF=0x1CAF6F8, DSQ_REC=0x28B3FBC, ANGLE_REC=0x28B039C, ROW_FLAGS=0x1C,
               VFN=dict(leaf_of_group=2, pick=8, enter=12, key_screen=34, row_shown=52, key_disabled=71, grey=72, page_list=90,
                        press_event=133, event_menu_id=137, column=153, availability=337, alias_check=218, ckey_list=237, fn_list=239),
               LIST_TAB_BYTES=0xC70, LIST_GROUP_BYTES=0xD4, LIST_GROUPS=15, NATIVE_WORD=(0x7E2B9E8 + 0x22AB8, 0x26F49B4))

STATUS = {
    "col": "V-emu (column slot 153 returns 13 with product index 19; feature table 0x3571e58[19] = 5 -> column table 0x3a64bc0[4] = 13)",
    "option_index/options/leaf/leaf_number/dsq_group/rows/dsq_setting": "V-emu (fwlib.derive + menu.py; the machine lists rows 3095..3097 under group 1012)",
    "row_bytes": "V (0xb8 stride of the option rows; ZV-E1 rows start one word earlier: text +0x04, class words +0x1c, +0x58.. as A7C II)",
    "donors/donor_setting/donor_group": "V-emu (Angle leaf 412 rows 1477..1505, last six; each hidden, own inhibit fn used once, group 411, setting 0x619)",
    "group_array/group_container/event_array/event_container/event_pairs": "V-emu (trees rewritten in the machine after menu_tables_static_init)",
    "ev_on/ev_off/ev_mid/ev_leaf": "V-emu (Viewfinder Magnifi. leaf 1000 @0x54f9e58: hidden in column 13, events unused by shown leaves, both -> 999 only; "
                                   "the machine: press event 0x21600a0, both events map back to 1012)",
    "key_screen": "V-emu for (0x48b -> 0xc5): stock key screen read 0x2cf (the menu page), planned 0xc5. 0xc5's screen record equals the A7C II's "
                  "0xd4 record word for word (except the id) and Gamma Disp. Assist Typ. uses 0xc5 here (0xd4 on the A7C II). "
                  "NOT shown: that 0xc5 opens as a key screen on a camera (the A7 IV's menu page crashed when a key opened it, F1223)",
    "stock_cb": "V (leaf 0x54e2ea8 read directly)",
    "ck.*": "V-emu (Display Option tab 4 group 6 @0x3b1a578, count 4, slot 4 free @0x3b1a9c4, like = Gamma Disp. Assist Typ. 0x3f3 with the "
            "same 14 key-type bytes; data index 0x3f5 -> menu id 1012 via item map 0x3a8b010; De-Squeeze then in all six custom-key lists, "
            "not in the Fn lists). tabs=6: I (the builder's loop bound is data; the machine's 6-tab parse found it)",
    "ck.menu_group": "V (0x38 = 56, the Display Option title 0x2006072 group)",
    "text": "V (same ids and strings in string_english*.uxc)",
    "funcs.dlsym/system_mode/vdf_layout": "V (lcdcycle_zv_v1's calls; system mode body: adrp 0x7e2b000 + 0x9e8 + 0xced0, ret)",
    "funcs.sony_get/sony_commit": "V (the leaf's +0x78 / +0x88)",
    "calls.lock_ctor/dsq_word/value_of/sony_apply": "V (the getter's and commit's call positions, as find_dsqmenu_c2.m2_a7c2); lock_ctor and "
                                                    "value_of also M (unique 24-word masked match)",
    "calls.sm_offset": "V (0xced0; A7C II 0xcf50)",
    "calls.vdf_detail": "V + M (the wrapper's 2nd bl; unique 24-word masked match of the A7C II's 0x34f132c)",
    "libobj": "V (dynsym sys_getInstance 0x174428 -> impl 0x2eb9a0; text maker = the unique copy of the A7 IV / A7C II maker's 32 bytes)",
    "cp.fit/ratio/A/B/SS/SF/SJ/SK": "V (fit byte-identical; ratio equal after normalisation; A and B equal lcdcycle_zv_v1's lines); "
                                    "geometry: lines.py runs both bodies' fit / ratio in Unicorn for all 9 states x panels: 648 cases, 0 differences",
    "cp.T/ST/tables": "V (lcdfill_zv_v2's entries 0xe9b420 / 0xe9b498 hold (0,38,640,404); 0xe9b408 / 0xe9b480 hold (0,0,640,480))",
    "cp.layout/on_check/calculator/layout_window": "V (layout 0x1f5f60: the window +0x29e..+0x2e2 calls fit, ?, on_check 0x6cf0f0, calculator "
                                                   "0x6ba80a, ratio, at the A7C II's offsets)",
    "cp.on_check_reads": "V, with a difference: 0x6cf0f0 reads slot 0x778 byte 0 / byte 1 == 1 as the A7C II, but first has one more way to "
                         "answer 0 (a tag-3 record whose word +0x34 == 1), like the FX2's second condition. It only turns the native "
                         "calculator off more often, so keeping Sony's setting 0x7c3 at Off stays sufficient (I)",
    "lines (descriptors, guards)": "V (lines.py: every guard in its 64-byte line, no guard a word any line or lcdfill_zv_v2 / lcdcycle_zv_v1 "
                                   "writes, stock words as expected). Differences: no T2/ST2; ST0/ST0b share T0's line and ST1 T1's line "
                                   "(the builder's straddles() must accept the pairs, as A/SF and B/SK)",
    "machine INIT": "V-emu (0x17f55bc: the A7C II's 0x10-byte pre-prologue before 0x17f55cc; the init ran and built both containers)",
    "machine LOCKS/NOTIFY/DSQ_REC/ANGLE_REC/GROUP_OF": "M (unique masked matches / the inhibit functions' shape) and V-emu (the run needed them)",
    "machine VFN slots": "V-emu by behaviour (each slot gave the A7C II's expected answer); code match vslots.json 0.6..1.0, vcall votes agree "
                         "for 2, 12, 52, 71, 72, 90, 153, 241, 244. Weakest: alias_check 218 (0.71): it answers 1 for everything here, "
                         "as on the A7C II, so the check that uses it cannot fail; row_shown 52 (0.60) is backed by the listed/shown results",
    "PRODUCT_INDEX/PRODUCT": "I (global 0x567f480 read by the column function's callee; 19 is one index that yields column 13: the camera's "
                             "run-time value was not read)",
    "magic": "P ('DSQZ')", "design/pool_h/evidence": "P (names only; nothing built)",
    "dsq_shown/off_alias": "V (leaf +0x46 and the rows' column-13 words are 0; Off row 3095 value 0)",
}

if __name__ == "__main__":
    for k, v in STATUS.items():
        print("%-60s %s" % (k, v))

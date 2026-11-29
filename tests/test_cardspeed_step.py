import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/cardspeed_off_zv_v1.json"


class CardSpeedStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("f18", "f19", "f20"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_design_is_two_nops_inside_its_guard(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        g = int(d["guard"]["va"], 16)
        stock = bytes.fromhex(d["guard"]["stock"])
        self.assertEqual(len(stock), d["guard"]["len"])
        self.assertEqual(len(d["sites"]), 2)
        for s in d["sites"]:
            va = int(s["va"], 16)
            self.assertEqual(s["new"], "1f2003d5")                       # NOP
            self.assertEqual(s["stock"], "600200b9")                     # str w0, [x19]
            self.assertTrue(g <= va and va + 4 <= g + len(stock))
            self.assertEqual(stock[va - g:va - g + 4].hex(), s["stock"])

    def test_plan_uses_its_own_check(self):
        self.assertEqual(zv_apply.STEPS["cardspeed"], ("f18", "f19"))
        self.assertEqual(zv_apply.STEPS["cardspeed-putback"], ("f20",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["cardspeed"], True), ("f18", "f19"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_launchers_and_window(self):
        for name in ("cardspeed_apply", "cardspeed_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("cardspeed",), args)
        self.assertIn(("cardspeed-putback",), args)


if __name__ == "__main__":
    unittest.main()

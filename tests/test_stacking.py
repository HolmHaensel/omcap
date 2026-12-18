"""Astro session folders and the generated Siril script / DSS file list (no stacker needed)."""
import os
import tempfile
import unittest

from omcap import stacking


class Stacking(unittest.TestCase):
    def _session(self, lights=3, darks=2, flats=0, biases=0):
        root = stacking.make_session(os.path.join(tempfile.mkdtemp(), "astro_x"))
        for kind, n in (("lights", lights), ("darks", darks), ("flats", flats), ("biases", biases)):
            for i in range(n):
                for ext in (".ORF", ".JPG"):
                    open(os.path.join(root, kind, "P%d%s" % (i, ext)), "wb").close()
        return root

    def test_raw_preferred_and_counts(self):
        root = self._session()
        self.assertEqual(stacking.counts(root), {"lights": 3, "darks": 2, "flats": 0, "biases": 0})
        self.assertTrue(all(p.endswith(".ORF") for p in stacking.frames(root, "lights")))

    def test_siril_script_uses_only_present_masters(self):
        s = stacking.siril_script(self._session())
        self.assertIn("stack dark rej 3 3 -nonorm -out=master_dark", s)
        self.assertIn("calibrate light -dark=master_dark -cc=dark -cfa", s)
        self.assertNotIn("flat", s)
        s = stacking.siril_script(self._session(darks=0, flats=2, biases=2))
        self.assertIn("calibrate flat -bias=master_bias", s)
        self.assertIn("calibrate light -bias=master_bias -flat=master_flat", s)
        self.assertTrue(s.rstrip().endswith("close"))

    def test_dss_list_and_minimum(self):
        lst = stacking.dss_filelist(self._session(flats=1, biases=1))
        rows = lst.split("\r\n")
        self.assertEqual(rows[:2], ["DSS file list", "CHECKED\tTYPE\tFILE"])
        self.assertEqual(sum(r.startswith("1\tlight\t") for r in rows), 3)
        self.assertEqual(sum(r.startswith("1\toffset\t") for r in rows), 1)
        with self.assertRaises(ValueError):
            stacking.siril_script(self._session(lights=1))

    def test_no_stacker_is_a_clear_error(self):
        from unittest import mock
        with mock.patch.object(stacking, "stackers", return_value={"siril": None, "dss": None}):
            with self.assertRaises(RuntimeError) as ctx:
                stacking.stack(self._session())
        self.assertIn("Siril", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

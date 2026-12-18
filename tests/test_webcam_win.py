"""Windows webcam sender (omcap.webcam_win): frame fitting runs everywhere; softcam itself only on Windows."""
import unittest

try:
    from PIL import Image
except ImportError:  # Pillow comes with imageio in CI
    Image = None

from omcap import webcam_win


@unittest.skipIf(Image is None, "needs Pillow")
class FitFrameTest(unittest.TestCase):
    W, H = 64, 36

    def px(self, data, x, y):
        i = (y * self.W + x) * 3
        return tuple(data[i:i + 3])

    def test_landscape_fills_and_is_bgr(self):
        img = Image.new("RGB", (128, 72), (255, 0, 0))  # red
        out = webcam_win.fit_frame(img, 0, self.W, self.H)
        self.assertEqual(len(out), self.W * self.H * 3)
        self.assertEqual(self.px(out, 32, 18), (0, 0, 255))  # BGR order
        self.assertEqual(self.px(out, 0, 0), (0, 0, 255))  # same aspect: no bars

    def test_4_3_gets_pillarbox(self):
        img = Image.new("RGB", (48, 36), (0, 255, 0))
        out = webcam_win.fit_frame(img, 0, self.W, self.H)
        self.assertEqual(self.px(out, 0, 18), (0, 0, 0))
        self.assertEqual(self.px(out, 32, 18), (0, 255, 0))

    def test_portrait_turned_upright_clockwise(self):
        # landscape frame of a camera held in portrait: left half white, right half blue.
        img = Image.new("RGB", (40, 30), (255, 255, 255))
        img.paste((0, 0, 255), (20, 0, 40, 30))
        out = webcam_win.fit_frame(img, 90, self.W, self.H)
        # turned 90° clockwise: the left half lands on top, the right half at the bottom
        self.assertEqual(self.px(out, 32, 4), (255, 255, 255))
        self.assertEqual(self.px(out, 32, 32), (255, 0, 0))  # blue in BGR
        self.assertEqual(self.px(out, 2, 18), (0, 0, 0))  # pillarbox

    def test_black_frame_size(self):
        self.assertEqual(webcam_win.black_frame(8, 4), bytes(96))


class MainTest(unittest.TestCase):
    def test_refuses_other_platforms(self):
        import sys
        if sys.platform == "win32":
            self.skipTest("Windows")
        with self.assertRaises(SystemExit):
            webcam_win.main([])


if __name__ == "__main__":
    unittest.main()

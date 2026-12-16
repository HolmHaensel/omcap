"""Connecting must not wait for the card index (REQ-F28): it is read later, in short steps, and kept on disk.

Seen 2026-12-13: with a card full of pictures the start took minutes, after formatting it was fast."""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from omcap import ptp, ptp_gphoto as pg, server, usb_camera

STORE = 0x00010001


def info(name, parent, folder=False, size=100):
    return {"storage": STORE, "format": 0x3001 if folder else 0x3801, "size": size, "width": 0, "height": 0,
            "parent": parent, "folder": folder, "name": name, "captured": "20261213T120000", "modified": ""}


class BigCard:
    """DCIM(1)/100OLYMP(2) with `n` files (handles 10..), each info costs `delay` seconds."""

    def __init__(self, n=200, delay=0.0):
        self.objects = {1: info("DCIM", 0, True), 2: info("100OLYMP", 1, True)}
        for i in range(n):
            self.objects[10 + i] = info("P%07d.JPG" % i, 2)
        self.delay = delay
        self.info_calls = 0
        self.queue = []

    def handles(self):
        return list(self.objects)

    def object_info(self, h):
        self.info_calls += 1
        if self.delay:
            time.sleep(self.delay)
        if h not in self.objects:
            raise ptp.PtpError("invalid handle", code=0x2009)
        return self.objects[h]

    def event(self, timeout):
        return self.queue.pop(0) if self.queue else None


def camera(fake, cache=None):
    c = pg.Camera()
    c._index = pg.CardIndex(cache)
    c._ptp = fake
    return c


class Steps(unittest.TestCase):
    def test_a_step_reads_a_part_and_the_rest_follows(self):
        card = BigCard(n=50)
        c = camera(card)
        done, read, total = c.index_step(0)  # budget 0: one info per step
        self.assertEqual((done, read, total), (False, 1, 52))
        while not done:
            done, read, total = c.index_step(0.05)
        self.assertEqual(read, total)
        self.assertEqual(card.info_calls, 52)

    def test_step_keeps_to_its_budget(self):
        card = BigCard(n=100, delay=0.01)
        c = camera(card)
        t0 = time.monotonic()
        c.index_step(0.05)
        self.assertLess(time.monotonic() - t0, 0.5)
        self.assertLess(card.info_calls, 30)

    def test_a_stopped_read_goes_on_at_the_next_connect(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "idx.json")
            first = BigCard(n=40)
            c = camera(first, path)
            for _ in range(10):
                c.index_step(0)  # 10 infos, then the app is closed
            second = BigCard(n=40)
            c2 = camera(second, path)
            done = False
            while not done:
                done, read, total = c2.index_step(1.0)
            # spot check (up to 4) plus the 42 - 10 infos still missing
            self.assertLessEqual(second.info_calls, 4 + 32)
            self.assertEqual(c2.folder_list_files("/store_00010001/DCIM/100OLYMP").count(), 40)

    def test_an_erased_file_is_skipped(self):
        card = BigCard(n=5)
        c = camera(card)
        c.index_step(0)  # handles read
        del card.objects[12]
        done = False
        while not done:
            done, read, total = c.index_step(1.0)
        self.assertEqual(c.folder_list_files("/store_00010001/DCIM/100OLYMP").count(), 4)


class NewShotWhileReading(unittest.TestCase):
    def test_new_file_gets_its_path_without_reading_the_whole_card(self):
        card = BigCard(n=300)
        c = camera(card)
        card.objects[999] = info("P9999999.JPG", 2)
        card.queue = [(0xC002, (999,))]
        kind, data = c.wait_for_event(100)
        self.assertEqual(kind, pg.GP_EVENT_FILE_ADDED)
        self.assertEqual((data.folder, data.name), ("/store_00010001/DCIM/100OLYMP", "P9999999.JPG"))
        self.assertLessEqual(card.info_calls, 3)  # the file and its two folders

    def test_new_file_can_be_read_before_the_index_is_complete(self):
        card = BigCard(n=300)
        c = camera(card)
        card.objects[999] = info("P9999999.JPG", 2, size=4321)
        card.queue = [(0xC002, (999,))]
        c.wait_for_event(100)
        calls = card.info_calls
        self.assertEqual(c.file_get_info("/store_00010001/DCIM/100OLYMP", "P9999999.JPG").file.size, 4321)
        self.assertEqual(card.info_calls, calls)  # the other 300 files are not read for it
        self.assertFalse(c._index.loaded)

    def test_new_file_is_saved_only_when_the_session_ends(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "idx.json")
            card = BigCard(n=3)
            c = camera(card, path)
            c.folder_list_files("/store_00010001/DCIM/100OLYMP")  # complete index, saved
            card.objects[999] = info("P9999999.JPG", 2, size=10)
            card.queue = [(0xC002, (999,))]
            c.wait_for_event(100)
            self.assertNotIn(999, pg.CardIndex(path)._read_cache())  # the camera may still be writing it
            card.objects[999] = info("P9999999.JPG", 2, size=5000)  # file complete
            card.pc_mode = lambda on, wait=0: True
            card.close = lambda: None
            c.exit()
            self.assertEqual(pg.CardIndex(path)._read_cache()[999][3], 5000)


class UsbCameraRead(unittest.TestCase):
    def cam(self, c):
        u = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        u._c, u.gp, u._lock = c, pg, threading.Lock()
        u._hold, u.stage, u.shooting, u.gone, u.card = 0, 0, False, False, True
        return u

    def test_reads_in_steps_and_reports_progress(self):
        u = self.cam(camera(BigCard(n=30)))
        seen = []
        with mock.patch.object(usb_camera.UsbCamera, "INDEX_STEP", 0.0), mock.patch.object(usb_camera.time, "sleep"):
            self.assertTrue(u.read_card_index(progress=lambda r, t: seen.append((r, t))))
        self.assertGreater(len(seen), 1)
        self.assertEqual(seen[-1], (32, 32))

    def test_stop_ends_the_read(self):
        u = self.cam(camera(BigCard(n=30)))
        stop = threading.Event()
        with mock.patch.object(usb_camera.UsbCamera, "INDEX_STEP", 0.0), mock.patch.object(usb_camera.time, "sleep"):
            self.assertFalse(u.read_card_index(stop, progress=lambda r, t: r >= 5 and stop.set()))
        self.assertFalse(u._c._index.loaded)

    def test_no_card_needs_no_read(self):
        u = self.cam(camera(BigCard(n=3)))
        u.card = False
        self.assertTrue(u.read_card_index())
        self.assertEqual(u._c._index.started, False)

    def test_a_card_that_is_still_waking_up_is_read_after_all(self):
        c = camera(BigCard(n=3))
        real = c.index_step
        answers = [pg.GPhoto2Error("PTP 0x1007 answered 0x2013")] * 2

        def step(budget):
            if answers:
                raise answers.pop(0)
            return real(budget)
        c.index_step = step
        u = self.cam(c)
        with mock.patch.object(usb_camera.time, "sleep"):
            self.assertTrue(u.read_card_index())
        self.assertTrue(c._index.loaded)
        self.assertTrue(u.card)

    def test_no_card_answers_in_a_row_mean_no_card(self):
        c = camera(BigCard(n=3))

        def step(budget):
            raise pg.GPhoto2Error("PTP 0x1007 answered 0x2013")
        c.index_step = step
        u = self.cam(c)
        with mock.patch.object(usb_camera.time, "sleep"):
            self.assertTrue(u.read_card_index())
        self.assertIs(u.card, False)

    def test_libgphoto2_has_no_stepwise_read(self):
        self.assertIsNone(self.cam(object()).read_card_index())


class Server(unittest.TestCase):
    def setUp(self):
        self.old = (server.cam, dict(server.state))

    def tearDown(self):
        server.cam = self.old[0]
        server.state.clear()
        server.state.update(self.old[1])

    def wait(self, cond):
        for _ in range(200):
            if cond():
                return
            time.sleep(0.01)
        self.fail("timeout")

    def test_camera_stays_usable_while_reading_and_stop_works(self):
        gate = threading.Event()

        class Fake:
            def read_card_index(self, stop, progress):
                progress(5, 100)
                gate.set()
                stop.wait(5)
                return False

            def card_index_progress(self):
                return 5, 100

        server.cam = Fake()
        server.start_index(server.cam)
        gate.wait(2)
        self.assertEqual(server.state["card_index"], {"running": True, "read": 5, "total": 100, "done": False})
        self.assertFalse(server.state["indexing"])  # shooting is not blocked
        server.stop_index()
        self.wait(lambda: not server.state["card_index"]["running"])
        self.assertFalse(server.state["card_index"]["done"])

    def test_complete_read_finds_the_newest_jpg(self):
        class Fake:
            def read_card_index(self, stop, progress):
                return True

            def warm_index(self):
                return "/store_00010001/DCIM/100OLYMP/P1.JPG"

        server.cam = Fake()
        server.start_index(server.cam)
        self.wait(lambda: not server.state["card_index"]["running"])
        self.assertTrue(server.state["card_index"]["done"])

    def test_no_card_skips_the_newest_jpg(self):
        class Fake:
            card = None

            def read_card_index(self, stop, progress):
                self.card = False
                return True

            def warm_index(self):
                raise AssertionError("not without a card")

        server.cam = Fake()
        with mock.patch("builtins.print") as out:
            server.start_index(server.cam)
            self.wait(lambda: not server.state["card_index"]["running"])
        self.assertIn(mock.call("USB card index: no card", flush=True), out.call_args_list)

    def test_libgphoto2_keeps_the_old_way(self):
        gate = threading.Event()

        class Fake:
            def read_card_index(self, stop, progress):
                return None

            def warm_index(self):
                gate.wait(2)
                return None

        server.cam = Fake()
        server.start_index(server.cam)
        self.wait(lambda: server.state["indexing"])
        self.assertIsNone(server.state["card_index"])
        gate.set()
        self.wait(lambda: not server.state["indexing"])


class Auto(unittest.TestCase):
    def test_auto_tries_the_own_layer_three_times(self):
        with mock.patch.object(usb_camera.UsbCamera, "_open") as op, \
                mock.patch.object(usb_camera.UsbCamera, "CARD_SETTLE", (0.0, 0.0, 0.0)), \
                mock.patch.object(usb_camera.UsbCamera, "_has_widget", return_value=False), \
                mock.patch.object(usb_camera.UsbCamera, "_card_state", return_value=True):
            usb_camera.UsbCamera(backend="auto")
        self.assertEqual(op.call_args_list[0], mock.call(tries=3))


if __name__ == "__main__":
    unittest.main()

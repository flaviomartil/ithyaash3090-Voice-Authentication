"""Unit tests for the Fluent Desktop App Shell (Issue 32)."""

import unittest

from enrollment_app.app import NAV_ITEMS, query_input_devices
from enrollment_app.theme import PALETTE


class TestFluentShell(unittest.TestCase):
    def test_theme_palette_tokens_present(self):
        for key in ("bg_window", "bg_sidebar", "bg_card", "accent", "success", "warning", "danger"):
            self.assertIn(key, PALETTE)
            self.assertTrue(PALETTE[key].startswith("#"))

    def test_navigation_items_include_all_core_tabs(self):
        keys = [k for k, _ in NAV_ITEMS]
        self.assertEqual(keys, ["overview", "setup", "enroll", "security", "settings"])

    def test_query_input_devices_returns_aligned_lists(self):
        names, indices = query_input_devices()
        self.assertEqual(len(names), len(indices))

    def test_step_views_expose_next_navigation_callbacks(self):
        import ctypes
        from unittest.mock import patch
        from enrollment_app.app import EnrollmentApp

        with patch.object(ctypes.windll.shell32, "Shell_NotifyIconW", return_value=True):
            app = EnrollmentApp(start_minimized=True, enable_tray=False)
            app.update_idletasks()
            try:
                app.show_view("setup")
                setup_view = app._views["setup"]
                self.assertEqual(setup_view.next_btn.winfo_manager(), "")
                setup_view._on_next_clicked()
                self.assertEqual(app._active_key, "enroll")

                enroll_view = app._views["enroll"]
                self.assertEqual(enroll_view.next_button.winfo_manager(), "")
                enroll_view._on_next_clicked()
                self.assertEqual(app._active_key, "security")

                sec_view = app._views["security"]
                self.assertEqual(sec_view.next_btn.winfo_manager(), "")
                sec_view._on_next_clicked()
                self.assertEqual(app._active_key, "overview")
            finally:
                app.destroy()

    def test_reset_takes_button_clears_progress_and_restores_take_1(self):
        import ctypes
        from unittest.mock import patch
        from enrollment_app.app import EnrollmentApp

        with patch.object(ctypes.windll.shell32, "Shell_NotifyIconW", return_value=True):
            app = EnrollmentApp(start_minimized=False, enable_tray=False)
            app.show_view("enroll")
            app.update_idletasks()
            app.update()
            try:
                ev = app._views["enroll"]
                self.assertTrue(ev.reset_takes_button.winfo_ismapped())
                ev.engine.takes.append([0.1] * 8000)
                ev.reset_takes_button.invoke()
                app.update_idletasks()
                self.assertEqual(len(ev.engine.takes), 0)
                self.assertEqual(ev.record_button.cget("text"), "Record Take 1")
                self.assertEqual(ev.passphrase_entry.cget("state"), "normal")
            finally:
                app.destroy()

    def test_toggle_maximize_restore_button(self):
        from enrollment_app.app import EnrollmentApp

        class _DummyBtn:
            def __init__(self):
                self.text = "□"

            def configure(self, **kwargs):
                if "text" in kwargs:
                    self.text = kwargs["text"]

        app = object.__new__(EnrollmentApp)
        app._is_maximized = False
        app._restore_bounds = (940, 640, 100, 80)
        app._restore_geometry = "940x640+100+80"
        app.max_restore_btn = _DummyBtn()
        app._get_active_work_area = lambda: (0, 0, 1920, 1032)
        app._get_window_scaling = lambda: 1.0
        app.winfo_width = lambda: 940
        app.winfo_height = lambda: 640
        app.winfo_x = lambda: 100
        app.winfo_y = lambda: 80
        recorded = []
        app.geometry = lambda val=None: (recorded.append(val), "940x640+100+80")[1] if val is not None else "940x640+100+80"

        app.toggle_maximize_restore()
        self.assertTrue(app._is_maximized)
        self.assertEqual(app.max_restore_btn.text, "❐")
        self.assertEqual(recorded[-1], "1920x1032+0+0")

        app.toggle_maximize_restore()
        self.assertFalse(app._is_maximized)
        self.assertEqual(app.max_restore_btn.text, "□")
        self.assertEqual(recorded[-1], "940x640+100+80")

        # Verify physical geometry compensates for 150% DPI scaling without double-enlarging
        app._get_window_scaling = lambda: 1.5
        app._set_physical_geometry(1500, 900, 10, 20)
        self.assertEqual(recorded[-1], "1000x600+10+20")

        # Verify corner drag resize updates bounds and clears maximized state
        app._is_maximized = True
        app._min_bounds = (700, 460)
        app._resize_state = {"edge": "se", "rx": 500, "ry": 500, "x": 100, "y": 80, "w": 940, "h": 640}

        class _Ev:
            x_root = 620
            y_root = 580

        app._get_window_scaling = lambda: 1.0
        app._on_resize("se", _Ev())
        self.assertFalse(app._is_maximized)
        self.assertEqual(app._restore_bounds, (1060, 720, 100, 80))

    def test_lock_screen_pipe_ping_reports_ready_with_latency(self):
        from unittest.mock import patch

        from enrollment_app.app import format_lock_screen_pipe_result, ping_lock_screen_pipe

        class _FakePipe:
            def __init__(self):
                self.written = b""

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def write(self, data):
                self.written += data

            def readline(self):
                return b"STATUS:READY\n"

        fake = _FakePipe()
        with patch("builtins.open", return_value=fake):
            result = ping_lock_screen_pipe()

        self.assertEqual(fake.written, b"CMD:STATUS\n")
        self.assertTrue(result.ok)
        self.assertEqual(result.response, "STATUS:READY")
        self.assertIsNotNone(result.latency_ms)
        self.assertGreaterEqual(result.latency_ms, 0.0)
        text = format_lock_screen_pipe_result(result)
        self.assertIn("STATUS:READY", text)
        self.assertIn("ms", text)

    def test_lock_screen_pipe_ping_reports_offline_when_service_stopped(self):
        from unittest.mock import patch

        from enrollment_app.app import format_lock_screen_pipe_result, ping_lock_screen_pipe

        with patch("builtins.open", side_effect=FileNotFoundError):
            result = ping_lock_screen_pipe()

        self.assertFalse(result.ok)
        self.assertIsNone(result.latency_ms)
        text = format_lock_screen_pipe_result(result)
        self.assertIn("Offline", text)
        self.assertIn("VoiceAuthService is stopped", text)

    def test_lock_screen_pipe_ping_reports_unexpected_response(self):
        from unittest.mock import patch

        from enrollment_app.app import format_lock_screen_pipe_result, ping_lock_screen_pipe

        class _FakePipe:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def write(self, data):
                pass

            def readline(self):
                return b"STATUS:WEIRD\n"

        with patch("builtins.open", return_value=_FakePipe()):
            result = ping_lock_screen_pipe()

        self.assertFalse(result.ok)
        self.assertEqual(result.response, "STATUS:WEIRD")
        self.assertIn("STATUS:WEIRD", format_lock_screen_pipe_result(result))

    def test_overview_apply_pipe_ping_result_updates_label_and_button(self):
        from enrollment_app.app import LockScreenPipePingResult, OverviewView

        class _DummyWidget:
            def __init__(self):
                self.kwargs = {}

            def configure(self, **kwargs):
                self.kwargs.update(kwargs)

        view = object.__new__(OverviewView)
        view.pipe_test_btn = _DummyWidget()
        view.pipe_status_label = _DummyWidget()
        view._apply_pipe_ping_result(
            LockScreenPipePingResult(ok=True, response="STATUS:READY", latency_ms=1.25)
        )

        self.assertEqual(view.pipe_test_btn.kwargs["state"], "normal")
        self.assertEqual(view.pipe_test_btn.kwargs["text"], "Test Lock Screen Pipe (STATUS)")
        self.assertEqual(view.pipe_status_label.kwargs["text"], "Lock Screen Pipe: STATUS:READY (1.25 ms)")

        view._apply_pipe_ping_result(LockScreenPipePingResult(ok=False, detail="Offline - VoiceAuthService is stopped."))
        self.assertIn("Offline", view.pipe_status_label.kwargs["text"])

    def test_compute_responsive_geometry_scales_from_720p_to_4k(self):
        from enrollment_app.app import compute_responsive_geometry

        for work_w, work_h in ((1280, 680), (1366, 720), (1920, 1032), (2560, 1392), (3840, 2112)):
            w, h, x, y, min_w, min_h = compute_responsive_geometry(work_w, work_h)
            self.assertLessEqual(w, work_w - 20)
            self.assertLessEqual(h, work_h - 20)
            self.assertGreaterEqual(x, 8)
            self.assertGreaterEqual(y, 8)
            self.assertLessEqual(min_w, w)
            self.assertLessEqual(min_h, h)


if __name__ == "__main__":
    unittest.main()

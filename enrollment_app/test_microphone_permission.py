"""Unit tests for Windows microphone-access-denied fallback (Issue 184)."""

import os
import unittest
from unittest.mock import patch

from enrollment_app.mic_config import (
    MICROPHONE_ACCESS_DENIED_MESSAGE,
    friendly_microphone_open_error,
    is_microphone_permission_denied,
    open_windows_microphone_settings,
)

SETTINGS_PATH = "Settings > Privacy & security > Microphone"


class TestMicrophonePermissionHelpers(unittest.TestCase):
    def test_denied_message_directs_user_to_privacy_settings(self):
        self.assertIn(SETTINGS_PATH, MICROPHONE_ACCESS_DENIED_MESSAGE)
        self.assertNotIn("Traceback", MICROPHONE_ACCESS_DENIED_MESSAGE)

    def test_detects_os_permission_denial_variants(self):
        cases = [
            PermissionError("Permission denied"),
            RuntimeError("Error opening InputStream: Permission denied"),
            RuntimeError("[PaErrorCode -9986] Internal PortAudio error: AUDCLNT_E_ACCESSDENIED (0x8889000A)"),
            RuntimeError("Windows blocked microphone access for desktop apps"),
            "microphone access is denied by privacy settings",
            OSError(13, "Permission denied"),
        ]
        for err in cases:
            with self.subTest(err=err):
                self.assertTrue(is_microphone_permission_denied(err), err)

    def test_non_permission_mic_errors_are_not_flagged(self):
        for err in (RuntimeError("Device unavailable"), RuntimeError("Invalid sample rate"), None, ""):
            with self.subTest(err=err):
                self.assertFalse(is_microphone_permission_denied(err))

    def test_friendly_message_for_denied_has_no_traceback(self):
        msg = friendly_microphone_open_error(PermissionError("Permission denied"))
        self.assertEqual(msg, MICROPHONE_ACCESS_DENIED_MESSAGE)
        self.assertIn(SETTINGS_PATH, msg)
        self.assertNotIn("Traceback", msg)

    def test_friendly_message_for_generic_error_keeps_detail(self):
        msg = friendly_microphone_open_error(RuntimeError("Device unavailable"))
        self.assertIn("Device unavailable", msg)
        self.assertNotIn("Traceback", msg)
        self.assertNotIn(SETTINGS_PATH, msg)

    def test_open_windows_microphone_settings_never_raises_off_windows(self):
        if os.name == "nt":
            self.skipTest("Would open Windows Settings on this platform")
        self.assertFalse(open_windows_microphone_settings())


class TestMicrophonePermissionAppPaths(unittest.TestCase):
    """App/wizard wiring: mic-open permission denial must never propagate."""

    def _import_app(self):
        try:
            import enrollment_app.app as app_module
        except Exception as exc:  # Headless Linux without PortAudio/display
            self.skipTest(f"enrollment_app.app unavailable in this environment: {exc}")
        return app_module

    def _import_wizard(self):
        try:
            from enrollment_app.enrollment_wizard import EnrollmentWizardView

            return EnrollmentWizardView
        except Exception as exc:
            self.skipTest(f"enrollment_wizard unavailable in this environment: {exc}")

    def test_query_input_devices_permission_denied_returns_friendly_message(self):
        app_module = self._import_app()
        with patch.object(
            app_module.sd, "query_devices", side_effect=PermissionError("Permission denied")
        ):
            names, indices, error = app_module.query_input_devices_with_status()
            self.assertEqual((names, indices), ([], []))
            self.assertIn(SETTINGS_PATH, error or "")
            # Back-compatible two-tuple API also never raises.
            self.assertEqual(app_module.query_input_devices(), ([], []))

    def test_overview_mic_banner_shows_denied_message(self):
        app_module = self._import_app()

        class _DummyLabel:
            def __init__(self):
                self.props = {}

            def configure(self, **kwargs):
                self.props.update(kwargs)

        class _DummyApp:
            microphone_error_message = MICROPHONE_ACCESS_DENIED_MESSAGE
            device_names = []

        view = object.__new__(app_module.OverviewView)
        view.app = _DummyApp()
        view.mic_summary_label = _DummyLabel()
        view._update_mic_banner()
        self.assertIn(SETTINGS_PATH, view.mic_summary_label.props.get("text", ""))

    def test_report_callback_exception_denied_shows_message_without_traceback(self):
        app_module = self._import_app()
        app = object.__new__(app_module.EnrollmentApp)
        app._views = {}
        seen = []
        app.set_global_status = lambda text, ready: seen.append((text, ready))
        err = PermissionError("Permission denied")
        app.report_callback_exception(PermissionError, err, None)
        self.assertIn(SETTINGS_PATH, app.microphone_error_message or "")
        self.assertEqual(seen, [("Microphone Access Denied", False)])

    def test_run_live_mic_test_permission_denied_returns_friendly_message(self):
        self._import_wizard()
        from enrollment_app.mic_tester import run_live_mic_test

        with patch(
            "enrollment_app.enrollment_wizard.open_resilient_input_stream",
            side_effect=PermissionError("Permission denied"),
        ):
            res = run_live_mic_test(0, duration_sec=0.01)
        self.assertFalse(res.ok)
        self.assertIn(SETTINGS_PATH, res.message)
        self.assertNotIn("Traceback", res.message)

    def test_handle_stream_error_denied_shows_settings_path(self):
        wizard_view_cls = self._import_wizard()
        from enrollment_app.enrollment_wizard import EnrollmentEngine

        class _DummyWidget:
            def __init__(self):
                self.props = {}

            def configure(self, **kwargs):
                self.props.update(kwargs)

        view = object.__new__(wizard_view_cls)
        view.engine = EnrollmentEngine(target_takes=5)
        view.is_recording = True
        view.vad_pill = _DummyWidget()
        view.instruction_label = _DummyWidget()
        view.record_button = _DummyWidget()
        view._handle_stream_error("Permission denied opening microphone")
        self.assertFalse(view.is_recording)
        self.assertIn(SETTINGS_PATH, view.instruction_label.props.get("text", ""))
        self.assertNotIn("Traceback", view.instruction_label.props.get("text", ""))


if __name__ == "__main__":
    unittest.main()

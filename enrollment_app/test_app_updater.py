"""Unit tests for in-app GitHub Release updater and SHA256 verification."""

import hashlib
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from enrollment_app.app_updater import (
    UpdateCheckResult,
    check_for_app_update,
    download_and_launch_update,
    get_current_version,
    is_newer_version,
    parse_semver,
    verify_sha256_manifest,
)
from enrollment_app.settings_view import execute_repair_action


class TestAppUpdater(unittest.TestCase):
    def test_semver_comparison_handles_v_prefix(self):
        self.assertEqual(parse_semver("v3.0.1"), (3, 0, 1))
        self.assertTrue(is_newer_version("v3.0.1", "3.0.0"))
        self.assertTrue(is_newer_version("v3.1.0", "v3.0.9"))
        self.assertFalse(is_newer_version("v3.0.0", "3.0.0"))
        self.assertFalse(is_newer_version("v2.0.1", "3.0.0"))

    def test_current_version_reads_repo_version_file(self):
        ver = get_current_version(BASE_DIR)
        self.assertRegex(ver, r"^\d+\.\d+\.\d+$")

    def test_check_for_app_update_finds_newer_exe_and_sums(self):
        payload = {
            "tag_name": "v3.1.0",
            "html_url": "https://example.invalid/releases/tag/v3.1.0",
            "body": "Bug fixes and speedups",
            "assets": [
                {
                    "name": "VoiceAuth-Setup.exe",
                    "browser_download_url": "https://example.invalid/VoiceAuth-Setup.exe",
                    "url": "https://api.example.invalid/assets/1",
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://example.invalid/SHA256SUMS.txt",
                    "url": "https://api.example.invalid/assets/2",
                },
            ],
        }
        res = check_for_app_update(
            current_version="3.0.0",
            token="",
            fetcher=lambda _url, _tok: payload,
        )
        self.assertTrue(res.ok)
        self.assertTrue(res.update_available)
        self.assertEqual(res.latest_version, "3.1.0")
        self.assertEqual(res.installer_name, "VoiceAuth-Setup.exe")
        self.assertIsNotNone(res.checksums_url)

    def test_download_and_launch_verifies_sha256_and_launches_with_target(self):
        exe_bytes = b"MZ-FAKE-INSTALLER-BYTES"
        sha = hashlib.sha256(exe_bytes).hexdigest()
        sums_bytes = f"{sha}  VoiceAuth-Setup.exe\n".encode("utf-8")

        res = UpdateCheckResult(
            ok=True,
            current_version="3.0.0",
            latest_version="3.1.0",
            update_available=True,
            installer_url="https://example.invalid/VoiceAuth-Setup.exe",
            installer_name="VoiceAuth-Setup.exe",
            checksums_url="https://example.invalid/SHA256SUMS.txt",
        )
        launched = []

        def _fake_dl(url, _tok, _octet):
            return sums_bytes if "SHA256SUMS" in url else exe_bytes

        def _fake_launch(cmd, cwd=None):
            launched.append((cmd, cwd))
            return MagicMock()

        with tempfile.TemporaryDirectory() as target:
            ok, msg = download_and_launch_update(
                res,
                target_dir=target,
                token="",
                downloader=_fake_dl,
                launcher=_fake_launch,
            )
            self.assertTrue(ok, msg)
            self.assertEqual(len(launched), 1)
            self.assertEqual(launched[0][0][1:], ["--target", target])

            # Tampered checksum must abort before launch
            bad_res = UpdateCheckResult(**{**res.__dict__})
            bad_sums = ("0" * 64 + "  VoiceAuth-Setup.exe\n").encode("utf-8")
            ok_bad, err_bad = download_and_launch_update(
                bad_res,
                target_dir=target,
                token="",
                downloader=lambda url, _t, _o: bad_sums if "SHA256SUMS" in url else exe_bytes,
                launcher=_fake_launch,
            )
            self.assertFalse(ok_bad)
            self.assertIn("SHA256", err_bad)

    def test_settings_repair_action_dispatches_update_checks(self):
        fake = UpdateCheckResult(ok=True, current_version="3.0.0", latest_version="3.0.0", update_available=False)
        with patch("enrollment_app.app_updater.check_for_app_update", return_value=fake):
            ok, msg = execute_repair_action("check_updates", base_dir=BASE_DIR)
        self.assertTrue(ok)
        self.assertIn("Up to date", msg)

    def test_verify_sha256_manifest_helper(self):
        with tempfile.NamedTemporaryFile(delete=False) as tf:
            tf.write(b"hello-world")
            path = tf.name
        try:
            good_sha = hashlib.sha256(b"hello-world").hexdigest()
            self.assertTrue(verify_sha256_manifest(path, "app.exe", f"{good_sha}  app.exe\n"))
            self.assertFalse(verify_sha256_manifest(path, "app.exe", f"{'f'*64}  app.exe\n"))
        finally:
            os.remove(path)

    def test_same_version_asset_digest_and_force_install(self):
        """Verify refreshed builds on the same tag (e.g. v3.0.0) are detected and installable."""
        import json

        with tempfile.TemporaryDirectory() as base:
            with open(os.path.join(base, "VERSION"), "w", encoding="utf-8") as vf:
                vf.write("3.0.0\n")
            with open(os.path.join(base, "VERSION_META.json"), "w", encoding="utf-8") as mf:
                json.dump({"version": "3.0.0", "digest": "sha256:old", "updated_at": "2026-12-05T14:50:14Z"}, mf)

            payload = {
                "tag_name": "v3.0.0",
                "html_url": "https://example.invalid/releases/tag/v3.0.0",
                "assets": [
                    {
                        "name": "VoiceAuth-Setup.exe",
                        "browser_download_url": "https://example.invalid/VoiceAuth-Setup.exe",
                        "digest": "sha256:new",
                        "updated_at": "2026-12-06T09:10:00Z",
                    }
                ],
            }
            res = check_for_app_update(token="", fetcher=lambda _u, _t: payload, base_dir=base)
            self.assertTrue(res.ok)
            self.assertTrue(res.update_available)
            self.assertTrue(res.same_version_update)

            # Force install also works cleanly even if local VERSION_META already matches
            same_res = UpdateCheckResult(
                ok=True,
                current_version="3.0.0",
                latest_version="3.0.0",
                update_available=False,
                installer_url="https://example.invalid/VoiceAuth-Setup.exe",
                installer_name="VoiceAuth-Setup.exe",
                asset_digest="sha256:new",
                asset_updated_at="2026-12-06T09:10:00Z",
            )
            launched = []
            ok, msg = download_and_launch_update(
                same_res,
                target_dir=base,
                token="",
                downloader=lambda _u, _t, _o: b"MZ-TEST",
                launcher=lambda cmd, cwd=None: launched.append(cmd) or MagicMock(),
                force=True,
            )
            self.assertTrue(ok, msg)
            self.assertEqual(len(launched), 1)
            with open(os.path.join(base, "VERSION_META.json"), encoding="utf-8") as mf:
                meta = json.load(mf)
            self.assertEqual(meta["digest"], "sha256:new")

    def test_same_version_timestamp_fallback_without_version_meta(self):
        import json

        with tempfile.TemporaryDirectory() as base:
            with open(os.path.join(base, "VERSION"), "w", encoding="utf-8") as vf:
                vf.write("3.0.0\n")
            with open(os.path.join(base, "build_meta.json"), "w", encoding="utf-8") as bf:
                json.dump({"version": "3.0.0", "built_at": "2026-12-05T14:00:00Z"}, bf)

            payload = {
                "tag_name": "v3.0.0",
                "assets": [
                    {
                        "name": "VoiceAuth-Setup.exe",
                        "browser_download_url": "https://example.invalid/VoiceAuth-Setup.exe",
                        "updated_at": "2026-12-05T16:30:00Z",
                    }
                ],
            }
            res = check_for_app_update(token="", fetcher=lambda _u, _t: payload, base_dir=base)
            self.assertTrue(res.update_available)
            self.assertTrue(res.same_version_update)

    def test_cross_host_redirect_strips_authorization_header(self):
        import urllib.request
        from enrollment_app.app_updater import _CrossHostNoAuthRedirectHandler

        handler = _CrossHostNoAuthRedirectHandler()
        orig_req = urllib.request.Request(
            "https://api.github.com/repos/ithyaash3090/Voice-Authentication/releases/assets/123",
            headers={
                "Authorization": "Bearer secret-token",
                "Accept": "application/octet-stream",
            },
        )
        redirected = handler.redirect_request(
            orig_req,
            None,
            302,
            "Found",
            {},
            "https://objects.githubusercontent.com/github-production-release-asset-123?sig=xyz",
        )
        self.assertIsNotNone(redirected)
        self.assertFalse(redirected.has_header("Authorization"))
        self.assertFalse(redirected.has_header("Accept"))


if __name__ == "__main__":
    unittest.main()

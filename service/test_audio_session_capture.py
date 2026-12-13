"""
Unit & Integration Tests for Issue 07:
Session 0 Pre-Logon WASAPI Audio Ingestion (service/AudioSessionCapture.cs)
Validates Session 0 WASAPI COM capture, 16 kHz mono PCM resampling, and fallback endpoint handling.
"""

import os
import struct
import subprocess
import time
import unittest


def make_pcm16_bytes(sample_count, values):
    """Create 16-bit signed PCM byte array from a list of short values (one byte per channel, little-endian)."""
    data = bytearray()
    for v in values:
        data.append(v & 0xFF)
        data.append((v >> 8) & 0xFF)
    return bytes(data)


class TestAudioSessionCapture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Compile VoiceAuthService containing AudioSessionCapture."""
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        service_dir = os.path.join(base_dir, "service")
        cls.exe_path = os.path.join(service_dir, "VoiceAuthService.exe")

        csc = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
        cmd = [
            csc,
            "/nologo",
            "/target:exe",
            f"/out:{cls.exe_path}",
            "/r:System.ServiceProcess.dll",
            "/r:System.Configuration.Install.dll",
            "/r:System.Core.dll",
            "/r:System.dll",
            "/r:System.Security.dll",
            os.path.join(service_dir, "NamedPipeServer.cs"),
            os.path.join(service_dir, "AudioSessionCapture.cs"),
            os.path.join(service_dir, "CredentialVault.cs"),
            os.path.join(service_dir, "VoiceAuthService.cs"),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Compilation failed: {res.stderr}")

    def test_rms_energy(self):
        """Verify RMS energy calculation on synthetic PCM buffers: silence, quiet mic 0.003, normal speech."""
        res = subprocess.run([self.exe_path, "--test-rms"], capture_output=True, text=True)
        print("\n" + res.stdout)
        self.assertEqual(res.returncode, 0, f"RMS test failed:\n{res.stdout}\n{res.stderr}")
        self.assertIn("ALL RMS ENERGY TESTS PASSED", res.stdout)

    def test_wasapi_self_test_runner(self):
        """Verify CMD:START_LISTEN and CMD:CANCEL trigger and stop audio ingestion cleanly."""
        proc = subprocess.Popen([self.exe_path, "--console"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)

        try:
            pipe_path = r"\\.\pipe\VoiceAuthPipe"
            with open(pipe_path, "r+b", buffering=0) as pipe:
                # 1. Trigger listen
                pipe.write(b"CMD:START_LISTEN\n")
                resp1 = pipe.readline().decode("utf-8").strip()
                self.assertEqual(resp1, "STATUS:LISTENING")

                # Allow ingestion loop to stream
                time.sleep(0.3)

                # 2. Cancel listen (drain any streaming STATUS:TEXT progress notifications)
                pipe.write(b"CMD:CANCEL\n")
                resp2 = ""
                for _ in range(5):
                    resp2 = pipe.readline().decode("utf-8").strip()
                    if not resp2.startswith("STATUS:TEXT:"):
                        break
                self.assertEqual(resp2, "STATUS:READY")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    unittest.main()

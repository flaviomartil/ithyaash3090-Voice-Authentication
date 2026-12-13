"""
scripts/lockscreen_diagnostics.py - Lock Screen Pre-Flight Diagnostic & Pipe Health Probe (Issue 31)
Verifies VoiceAuthService running state, Named Pipe ACLs/handshake, voiceprint,
DPAPI credential vault, offline models, and Windows Credential Provider registry keys.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from typing import List, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE_PATH = r"\\.\pipe\VoiceAuthPipe"
CLSID = "{B8A4620A-82E5-4C3D-88F4-44F4E25518D0}"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


@dataclass
class DiagnosticItem:
    """Single pre-flight health check item."""

    key: str
    label: str
    ok: bool
    status_code: str
    detail: str


@dataclass
class DiagnosticsReport:
    """Aggregated lock-screen readiness report."""

    ready_for_lockscreen: bool
    items: List[DiagnosticItem] = field(default_factory=list)

    def get(self, key: str) -> Optional[DiagnosticItem]:
        for item in self.items:
            if item.key == key:
                return item
        return None


def _run_quiet(cmd: List[str]) -> subprocess.CompletedProcess:
    kwargs = {"capture_output": True, "text": True, "timeout": 10}
    if os.name == "nt":
        kwargs["creationflags"] = CREATE_NO_WINDOW
    return subprocess.run(cmd, **kwargs)


def probe_named_pipe(pipe_path: str = PIPE_PATH) -> DiagnosticItem:
    """Test live connection & CMD:PING handshake against \\\\.\\pipe\\VoiceAuthPipe."""
    try:
        t0 = time.perf_counter()
        with open(pipe_path, "r+b", buffering=0) as pipe:
            pipe.write(b"CMD:PING\n")
            resp = pipe.readline().decode("utf-8", errors="replace").strip()
        latency_ms = (time.perf_counter() - t0) * 1000.0
        if resp == "STATUS:READY":
            return DiagnosticItem(
                key="pipe",
                label="Named Pipe IPC",
                ok=True,
                status_code="PIPE_READY",
                detail=f"Connected in {latency_ms:.2f} ms ({resp})",
            )
        return DiagnosticItem(
            key="pipe",
            label="Named Pipe IPC",
            ok=False,
            status_code="PIPE_BAD_RESPONSE",
            detail=f"Unexpected response: {resp or 'empty'}",
        )
    except FileNotFoundError:
        return DiagnosticItem(
            key="pipe",
            label="Named Pipe IPC",
            ok=False,
            status_code="PIPE_NOT_FOUND",
            detail="VoiceAuthPipe is not listening. Start VoiceAuthService.",
        )
    except PermissionError:
        return DiagnosticItem(
            key="pipe",
            label="Named Pipe IPC",
            ok=False,
            status_code="PIPE_ACCESS_DENIED",
            detail="Pipe ACL denied access. Reinstall VoiceAuthService.",
        )
    except Exception as exc:
        return DiagnosticItem(
            key="pipe",
            label="Named Pipe IPC",
            ok=False,
            status_code="PIPE_ERROR",
            detail=str(exc),
        )


def check_service_running() -> DiagnosticItem:
    """Query Windows Service Control Manager for VoiceAuthService."""
    try:
        res = _run_quiet(["sc", "query", "VoiceAuthService"])
        if res.returncode == 0 and "RUNNING" in res.stdout:
            return DiagnosticItem(
                key="service",
                label="Background Service",
                ok=True,
                status_code="SERVICE_RUNNING",
                detail="VoiceAuthService is RUNNING (LocalSystem).",
            )
        return DiagnosticItem(
            key="service",
            label="Background Service",
            ok=False,
            status_code="SERVICE_NOT_RUNNING",
            detail="VoiceAuthService is stopped or not installed.",
        )
    except Exception as exc:
        return DiagnosticItem(
            key="service",
            label="Background Service",
            ok=False,
            status_code="SERVICE_CHECK_ERROR",
            detail=str(exc),
        )


def check_voiceprint(base_dir: str = BASE_DIR) -> DiagnosticItem:
    """Verify user_voiceprint.dat exists and contains a valid embedding vector."""
    vp_path = os.path.join(base_dir, "user_voiceprint.dat")
    if not os.path.exists(vp_path):
        return DiagnosticItem(
            key="voiceprint",
            label="Voiceprint Profile",
            ok=False,
            status_code="VOICEPRINT_MISSING",
            detail="No enrolled voiceprint found. Complete 3-take enrollment.",
        )
    try:
        with open(vp_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        emb = data.get("embedding", [])
        phrase = data.get("passphrase", "")
        if len(emb) >= 64 and phrase:
            return DiagnosticItem(
                key="voiceprint",
                label="Voiceprint Profile",
                ok=True,
                status_code="VOICEPRINT_OK",
                detail=f"Enrolled ({len(emb)}-dim embedding, user '{data.get('username', 'User')}').",
            )
        return DiagnosticItem(
            key="voiceprint",
            label="Voiceprint Profile",
            ok=False,
            status_code="VOICEPRINT_CORRUPT",
            detail="Voiceprint file is incomplete. Please re-enroll.",
        )
    except Exception as exc:
        return DiagnosticItem(
            key="voiceprint",
            label="Voiceprint Profile",
            ok=False,
            status_code="VOICEPRINT_ERROR",
            detail=str(exc),
        )


def check_vault(base_dir: str = BASE_DIR) -> DiagnosticItem:
    """Verify DPAPI-encrypted vault.dat exists in service/."""
    vault_path = os.path.join(base_dir, "service", "vault.dat")
    if os.path.exists(vault_path) and os.path.getsize(vault_path) > 32:
        return DiagnosticItem(
            key="vault",
            label="DPAPI Password Vault",
            ok=True,
            status_code="VAULT_OK",
            detail="Encrypted Windows logon credential present.",
        )
    return DiagnosticItem(
        key="vault",
        label="DPAPI Password Vault",
        ok=False,
        status_code="VAULT_MISSING",
        detail="Windows password is not saved in DPAPI Vault yet.",
    )


def check_provider_registry() -> DiagnosticItem:
    """Verify Windows LogonUI Credential Provider CLSID is registered."""
    try:
        res1 = _run_quiet(["reg", "query", rf"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\{CLSID}"])
        res2 = _run_quiet(["reg", "query", rf"HKCR\CLSID\{CLSID}\InprocServer32"])
        if res1.returncode == 0 and res2.returncode == 0:
            return DiagnosticItem(
                key="provider",
                label="Lock Screen Provider",
                ok=True,
                status_code="PROVIDER_REGISTERED",
                detail="VoiceCredentialProvider.dll registered with LogonUI.",
            )
        return DiagnosticItem(
            key="provider",
            label="Lock Screen Provider",
            ok=False,
            status_code="PROVIDER_UNREGISTERED",
            detail="Lock Screen provider is not registered in Windows Registry.",
        )
    except Exception as exc:
        return DiagnosticItem(
            key="provider",
            label="Lock Screen Provider",
            ok=False,
            status_code="PROVIDER_CHECK_ERROR",
            detail=str(exc),
        )


def check_models(base_dir: str = BASE_DIR) -> DiagnosticItem:
    """Verify offline ECAPA-TDNN and Vosk models are present."""
    onnx_ok = os.path.isfile(os.path.join(base_dir, "models", "ecapa_tdnn.onnx"))
    vosk_dir = os.path.join(base_dir, "models", "vosk-model-small-en-us-0.15")
    vosk_ok = os.path.isdir(vosk_dir) and len(os.listdir(vosk_dir)) >= 3
    if onnx_ok and vosk_ok:
        return DiagnosticItem(
            key="models",
            label="Offline AI Models",
            ok=True,
            status_code="MODELS_OK",
            detail="ECAPA-TDNN ONNX and Vosk ASR ready.",
        )
    return DiagnosticItem(
        key="models",
        label="Offline AI Models",
        ok=False,
        status_code="MODELS_MISSING",
        detail="Offline AI weights missing. Run Setup to download.",
    )


def run_preflight_diagnostics(base_dir: str = BASE_DIR, pipe_path: str = PIPE_PATH) -> DiagnosticsReport:
    """Run all 6 pre-flight checks and return a unified DiagnosticsReport."""
    items = [
        check_models(base_dir=base_dir),
        check_voiceprint(base_dir=base_dir),
        check_vault(base_dir=base_dir),
        check_service_running(),
        probe_named_pipe(pipe_path=pipe_path),
        check_provider_registry(),
    ]
    return DiagnosticsReport(
        ready_for_lockscreen=all(item.ok for item in items),
        items=items,
    )


@dataclass
class MicProbeResult:
    """Result returned by probe_best_working_mic."""

    ok: bool
    device_index: Optional[int]
    device_name: str
    sample_rate: int
    detail: str


def probe_best_working_mic(candidate_indices: Optional[List[int]] = None) -> MicProbeResult:
    """Probe available microphones safely and return the first healthy stream endpoint."""
    try:
        import sounddevice as sd
        from enrollment_app.enrollment_wizard import open_resilient_input_stream
    except Exception as exc:
        return MicProbeResult(False, None, "", 0, f"Audio library unavailable: {exc}")

    try:
        devices = sd.query_devices()
    except Exception as exc:
        return MicProbeResult(False, None, "", 0, f"Unable to enumerate devices: {exc}")

    if candidate_indices is None:
        candidate_indices = [i for i, d in enumerate(devices) if d.get("max_input_channels", 0) > 0]

    last_err = None
    for idx in candidate_indices:
        if idx is None or not (0 <= idx < len(devices)):
            continue
        name = str(devices[idx].get("name", f"Microphone {idx}"))
        try:
            stream, actual_sr = open_resilient_input_stream(idx, target_rate=16000)
            try:
                with stream:
                    time.sleep(0.05)
                return MicProbeResult(
                    ok=True,
                    device_index=idx,
                    device_name=name,
                    sample_rate=actual_sr,
                    detail=f"Auto-selected working mic [{idx}] {name} ({actual_sr} Hz).",
                )
            finally:
                try:
                    stream.close()
                except Exception:
                    pass
        except Exception as exc:
            last_err = exc
            continue

    if last_err is not None:
        try:
            from enrollment_app.mic_config import (
                friendly_microphone_open_error,
                is_microphone_permission_denied,
            )

            if is_microphone_permission_denied(last_err):
                return MicProbeResult(False, None, "", 0, friendly_microphone_open_error(last_err))
        except Exception:
            pass
    return MicProbeResult(False, None, "", 0, "No working input microphone responded to stream probe.")


@dataclass
class UnlockLatencyBenchmark:
    """Breakdown of pre-logon verification pipeline latency (Issue 69)."""

    ok: bool
    vad_ms: float
    asr_ms: float
    speaker_ms: float
    liveness_ms: float
    total_ms: float
    pipe_ms: Optional[float]
    detail: str


def run_unlock_latency_benchmark(
    base_dir: str = BASE_DIR,
    pipe_path: str = PIPE_PATH,
    threshold_ms: float = 500.0,
) -> UnlockLatencyBenchmark:
    """Measure end-to-end VAD + Vosk ASR + ECAPA-TDNN + Liveness latency and optional pipe RTT."""
    import numpy as np
    from core_engine.anti_spoofing import SpectralLivenessFilter
    from core_engine.audio_capture import AudioCaptureEngine, AudioConfig, AudioPreprocessor
    from core_engine.phrase_recognizer import PhraseRecognizer
    from core_engine.speaker_verifier import SpeakerVerifier

    t = np.linspace(0, 1.5, int(16000 * 1.5), endpoint=False)
    synthetic_wave = (
        0.18 * np.sin(2 * np.pi * 150.0 * t)
        + 0.12 * np.sin(2 * np.pi * 300.0 * t)
        + 0.06 * np.sin(2 * np.pi * 920.0 * t)
    ).astype(np.float32)
    pcm = AudioPreprocessor.float32_to_pcm16(synthetic_wave)

    capture = AudioCaptureEngine(AudioConfig(sample_rate=16000))
    recognizer = PhraseRecognizer(grammar_mode="strict")
    verifier = SpeakerVerifier()
    liveness = SpectralLivenessFilter(sample_rate=16000)

    # Warm models with one quick call, then measure deterministic verification pass
    _ = verifier.extract_embedding(synthetic_wave)
    _ = recognizer.recognize(pcm, target_phrase="open my computer")

    t0 = time.perf_counter()
    res = capture.process_raw_pcm(pcm)
    vad_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    _ = recognizer.recognize(res.pcm_bytes if len(res.pcm_bytes) > 0 else pcm, target_phrase="open my computer")
    asr_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    emb = verifier.extract_embedding(synthetic_wave)
    _ = verifier.compute_similarity(emb, emb)
    speaker_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    _ = liveness.analyze_liveness(synthetic_wave, sample_rate=16000)
    liveness_ms = (time.perf_counter() - t0) * 1000.0

    total_ms = vad_ms + asr_ms + speaker_ms + liveness_ms

    pipe_ms: Optional[float] = None
    pipe_item = probe_named_pipe(pipe_path=pipe_path)
    if pipe_item.ok and "Connected in " in pipe_item.detail:
        try:
            pipe_ms = float(pipe_item.detail.split("Connected in ", 1)[1].split(" ms", 1)[0])
        except Exception:
            pipe_ms = None

    ok = total_ms < threshold_ms
    detail = (
        f"VAD={vad_ms:.1f}ms ASR={asr_ms:.1f}ms Speaker={speaker_ms:.1f}ms "
        f"Liveness={liveness_ms:.1f}ms Total={total_ms:.1f}ms"
        + (f" PipeRTT={pipe_ms:.2f}ms" if pipe_ms is not None else " (Pipe idle)")
    )
    return UnlockLatencyBenchmark(
        ok=ok,
        vad_ms=round(vad_ms, 2),
        asr_ms=round(asr_ms, 2),
        speaker_ms=round(speaker_ms, 2),
        liveness_ms=round(liveness_ms, 2),
        total_ms=round(total_ms, 2),
        pipe_ms=round(pipe_ms, 2) if pipe_ms is not None else None,
        detail=detail,
    )

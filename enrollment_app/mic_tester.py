"""
enrollment_app/mic_tester.py - Mandatory Pre-Enrollment Live Microphone Test (Issue 50)
Verifies that the selected input microphone actually captures live vocal energy before
starting 5-6 take voiceprint enrollment.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np


@dataclass
class MicPreTestResult:
    """Outcome of a pre-enrollment microphone signal check."""

    ok: bool
    status_code: str  # SIGNAL_OK | MUTED_OR_SILENT | TOO_QUIET | STREAM_ERROR
    peak_amplitude: float
    rms_level: float
    sample_rate: int
    message: str


def evaluate_mic_signal(
    audio_float: np.ndarray,
    sample_rate: int = 16000,
    min_peak: float = 0.025,
    min_rms: float = 0.003,
) -> MicPreTestResult:
    """Inspect captured float32 audio and classify whether live voice input is present."""
    arr = np.asarray(audio_float, dtype=np.float32).flatten()
    if len(arr) < max(1, int(sample_rate * 0.2)):
        return MicPreTestResult(
            ok=False,
            status_code="MUTED_OR_SILENT",
            peak_amplitude=0.0,
            rms_level=0.0,
            sample_rate=sample_rate,
            message="No audio samples captured. Select another microphone device.",
        )

    peak = float(np.max(np.abs(arr)))
    rms = float(np.sqrt(np.mean(np.square(arr))))

    if peak < 0.002:
        return MicPreTestResult(
            ok=False,
            status_code="MUTED_OR_SILENT",
            peak_amplitude=peak,
            rms_level=rms,
            sample_rate=sample_rate,
            message="Microphone signal is silent or muted. Check mic switch or select another device.",
        )

    if peak < min_peak or rms < min_rms:
        return MicPreTestResult(
            ok=False,
            status_code="TOO_QUIET",
            peak_amplitude=peak,
            rms_level=rms,
            sample_rate=sample_rate,
            message=f"Signal too weak (peak {peak:.3f}). Speak louder or switch microphone.",
        )

    return MicPreTestResult(
        ok=True,
        status_code="SIGNAL_OK",
        peak_amplitude=peak,
        rms_level=rms,
        sample_rate=sample_rate,
        message=f"Microphone verified (peak {peak:.2f}, RMS {rms:.3f} at {sample_rate} Hz). Ready to enroll!",
    )


def run_live_mic_test(
    device_index: Optional[int],
    duration_sec: float = 2.0,
    on_level: Optional[Callable[[float, float], None]] = None,
) -> MicPreTestResult:
    """Open resilient input stream for duration_sec and validate real vocal signal."""
    from enrollment_app.enrollment_wizard import (
        downmix_channels_to_mono,
        open_resilient_input_stream,
        resample_audio_to_16k,
    )

    buf = []
    actual_rate_box = [16000]

    def _cb(indata, frames, time_info, status):
        buf.append(indata.copy())
        if on_level:
            rms = float(np.sqrt(np.mean(np.square(indata))))
            total = max(1, int(duration_sec * actual_rate_box[0]))
            prog = min(1.0, (len(buf) * len(indata)) / total)
            on_level(min(1.0, rms * 6.0), prog)

    try:
        stream, actual_rate = open_resilient_input_stream(
            device_index,
            target_rate=16000,
            blocksize=1024,
            callback=_cb,
        )
        actual_rate_box[0] = actual_rate
        with stream:
            time.sleep(duration_sec)

        raw = downmix_channels_to_mono(np.concatenate(buf, axis=0)) if buf else np.zeros(0, dtype=np.float32)
        if actual_rate != 16000 and len(raw) > 0:
            raw = resample_audio_to_16k(raw, actual_rate, 16000)
            eval_rate = 16000
        else:
            eval_rate = actual_rate
        return evaluate_mic_signal(raw, sample_rate=eval_rate)
    except Exception as exc:
        from enrollment_app.mic_config import friendly_microphone_open_error

        return MicPreTestResult(
            ok=False,
            status_code="STREAM_ERROR",
            peak_amplitude=0.0,
            rms_level=0.0,
            sample_rate=0,
            message=friendly_microphone_open_error(exc),
        )

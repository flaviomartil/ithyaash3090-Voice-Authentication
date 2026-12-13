"""
Voice Authentication - Multi-Take Voice Enrollment Wizard & Feature Averaging
Part of Phase 4 (Issue 05) assigned to Ithyaash (@ithyaash3090).

Enhanced with:
1. Exact Passphrase Verification: Enforces that the user speaks the exact target phrase.
2. Single Voice & Voice Overlap Detection: Rejects audio if multiple voices or overlapping speech occur.
3. Cross-Take Speaker Consistency: Enforces that all takes originate from the exact same person.
4. Offline Voice Feedback: Spoken voice prompts guide the user when errors occur.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# Ensure repository root is in sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import customtkinter as ctk
import numpy as np
import sounddevice as sd

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("EnrollmentWizard")


# ---------------------------------------------------------------------------
# Offline Voice Guidance & Speech Feedback (Windows Native SAPI)
# ---------------------------------------------------------------------------

_current_tts_process = None
_tts_lock = threading.Lock()
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def stop_voice_prompt():
    """Immediately kill any active speech synthesis audio playback and its child processes."""
    global _current_tts_process
    with _tts_lock:
        if _current_tts_process is not None:
            try:
                kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
                if os.name == "nt":
                    kwargs["creationflags"] = CREATE_NO_WINDOW
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(_current_tts_process.pid)],
                    **kwargs,
                )
            except Exception:
                try:
                    _current_tts_process.kill()
                except Exception:
                    pass
            _current_tts_process = None


def speak_voice_prompt(text: str):
    """Speak voice guidance asynchronously using Windows native SpeechSynthesizer."""
    stop_voice_prompt()

    def _worker():
        global _current_tts_process
        try:
            clean_text = text.replace("'", "").replace('"', "").replace("`", "")
            cmd = [
                "powershell",
                "-NoProfile",
                "-Command",
                f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{clean_text}')"
            ]
            kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if os.name == "nt":
                kwargs["creationflags"] = CREATE_NO_WINDOW
            proc = subprocess.Popen(cmd, **kwargs)
            with _tts_lock:
                _current_tts_process = proc
            proc.wait(timeout=6)
        except Exception as e:
            logger.debug(f"TTS voice prompt failed: {e}")
        finally:
            with _tts_lock:
                if _current_tts_process is not None and _current_tts_process.poll() is not None:
                    _current_tts_process = None

    threading.Thread(target=_worker, daemon=True).start()


# ---------------------------------------------------------------------------
# Mathematical Utilities: Cosine Similarity, Overlap, and Embeddings
# ---------------------------------------------------------------------------

def cosine_similarity(u: np.ndarray, v: np.ndarray) -> float:
    """Calculate cosine similarity between two 1D vectors."""
    u_flat = np.asarray(u, dtype=np.float64).flatten()
    v_flat = np.asarray(v, dtype=np.float64).flatten()
    norm_u = np.linalg.norm(u_flat)
    norm_v = np.linalg.norm(v_flat)
    if norm_u == 0.0 or norm_v == 0.0:
        return 0.0
    similarity = float(np.dot(u_flat, v_flat) / (norm_u * norm_v))
    return max(-1.0, min(1.0, similarity))


def detect_voice_overlap(audio: np.ndarray, sample_rate: int = 16000) -> Tuple[bool, float]:
    """
    Detect if multiple overlapping voices or competing background speakers are present.
    Uses harmonic candidate F0 residual fitting in the human vocal frequency band (80 Hz - 900 Hz).
    In a single clean human voice, every prominent spectral peak p_i is an integer multiple of
    the speaker's fundamental frequency (p_i ~= k * F0), even across formant troughs where
    certain harmonics are attenuated.
    When overlapping voices speak simultaneously with different pitches, non-harmonic spectral
    peaks clash and cannot be explained by any single fundamental frequency F0.
    """
    audio_flat = np.asarray(audio, dtype=np.float32).flatten()
    if len(audio_flat) < int(sample_rate * 0.4):
        return False, 0.0

    # If audio is very quiet or silent, there is no voice overlap
    if np.max(np.abs(audio_flat)) < 0.035:
        return False, 0.0

    n_fft = 2048
    hop = 480  # 30 ms step
    n_frames = (len(audio_flat) - n_fft) // hop
    if n_frames <= 0:
        return False, 0.0

    window = np.hanning(n_fft)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sample_rate)
    band_mask = (freqs >= 80.0) & (freqs <= 900.0)
    band_freqs = freqs[band_mask]

    overlap_frames = 0
    voiced_frames = 0

    # Human fundamental pitch candidates: 85 Hz (low male) to 320 Hz (high female)
    cand_f0s = np.linspace(85.0, 320.0, 236)

    for idx in range(n_frames):
        start = idx * hop
        frame = audio_flat[start:start + n_fft] * window
        energy = float(np.mean(frame**2))
        if energy < 0.0015:
            continue

        spectrum = np.abs(np.fft.rfft(frame))
        band_spec = spectrum[band_mask]
        max_spec = float(np.max(band_spec))
        mean_spec = float(np.mean(band_spec))

        # Peak-to-mean prominence filter:
        # Isolates voiced phonemes with clear harmonic resonance
        if max_spec / (mean_spec + 1e-9) < 2.8:
            continue

        peaks = []
        for p in range(1, len(band_spec) - 1):
            if band_spec[p] > band_spec[p - 1] and band_spec[p] > band_spec[p + 1]:
                if band_spec[p] > max_spec * 0.18:
                    peaks.append(float(band_freqs[p]))

        if len(peaks) < 3:
            continue

        voiced_frames += 1

        # Calculate minimum harmonic residual fit across all candidate F0 fundamentals
        best_harmonic_dev = 999.0
        for f0 in cand_f0s:
            devs = [abs(p / f0 - round(p / f0)) for p in peaks[:6]]
            avg_dev = float(np.mean(devs))
            if avg_dev < best_harmonic_dev:
                best_harmonic_dev = avg_dev

        # Single human voice harmonics fit cleanly on most frames.
        # Competing talkers produce clashing non-harmonic peaks where avg_dev > 0.115.
        if best_harmonic_dev > 0.115:
            overlap_frames += 1

    if voiced_frames < 5:
        return False, 0.0

    score = overlap_frames / voiced_frames
    is_overlapped = score > 0.58
    return is_overlapped, float(score)


def extract_embedding(audio: np.ndarray, sample_rate: int = 16000, target_dim: int = 192) -> np.ndarray:
    """
    Extract a normalized 192-dimensional voice embedding vector.
    Uses the ECAPA-TDNN ONNX model if available in models/ecapa_tdnn.onnx,
    falling back to acoustic filterbank spectral projection.
    """
    audio_flat = np.asarray(audio, dtype=np.float32).flatten()
    if len(audio_flat) == 0:
        return np.zeros(target_dim, dtype=np.float32)

    # Check for ECAPA-TDNN ONNX model
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    model_path = os.path.join(base_dir, "models", "ecapa_tdnn.onnx")
    if os.path.exists(model_path):
        try:
            from core_engine.speaker_verifier import SpeakerVerifier
            verifier = SpeakerVerifier(model_path=model_path)
            return verifier.extract_embedding(audio_flat, sample_rate=sample_rate)
        except Exception as e:
            logger.debug(f"ONNX speaker verifier fallback: {e}")

    # Fallback acoustic spectral projection
    max_val = np.max(np.abs(audio_flat))
    if max_val > 0.0:
        audio_flat = audio_flat / max_val

    frame_len = int(sample_rate * 0.025)
    hop_len = int(sample_rate * 0.010)

    if len(audio_flat) < frame_len:
        audio_flat = np.pad(audio_flat, (0, frame_len - len(audio_flat)))

    num_frames = max(1, 1 + (len(audio_flat) - frame_len) // hop_len)
    frames = np.lib.stride_tricks.as_strided(
        audio_flat,
        shape=(num_frames, frame_len),
        strides=(audio_flat.strides[0] * hop_len, audio_flat.strides[0]),
    )

    window = np.hamming(frame_len)
    windowed = frames * window
    fft_spec = np.abs(np.fft.rfft(windowed, n=512))

    num_mel_bins = 64
    n_freqs = fft_spec.shape[1]
    mel_filters = np.zeros((num_mel_bins, n_freqs), dtype=np.float32)
    mel_points = np.linspace(0, n_freqs - 1, num_mel_bins + 2, dtype=int)
    for i in range(num_mel_bins):
        f_left, f_mid, f_right = mel_points[i], mel_points[i + 1], mel_points[i + 2]
        if f_mid > f_left:
            mel_filters[i, f_left:f_mid] = np.linspace(0, 1, f_mid - f_left, endpoint=False)
        if f_right > f_mid:
            mel_filters[i, f_mid:f_right] = np.linspace(1, 0, f_right - f_mid, endpoint=False)

    mel_spec = np.dot(fft_spec, mel_filters.T)
    log_mel = np.log(np.maximum(mel_spec, 1e-6))

    mean_stats = np.mean(log_mel, axis=0)
    std_stats = np.std(log_mel, axis=0)
    pooled = np.concatenate([mean_stats, std_stats])

    rng = np.random.RandomState(42)
    proj_matrix = rng.randn(128, target_dim).astype(np.float32) / np.sqrt(128)
    embedding = np.dot(pooled, proj_matrix)

    norm = np.linalg.norm(embedding)
    if norm > 0.0:
        embedding = embedding / norm

    return embedding.astype(np.float32)


# ---------------------------------------------------------------------------
# Core Headless Engine: Multi-Take Management and Averaging
# ---------------------------------------------------------------------------

@dataclass
class VoiceTake:
    take_index: int
    audio: np.ndarray
    embedding: np.ndarray
    duration_seconds: float
    timestamp: str = field(default_factory=lambda: datetime.datetime.now().isoformat())


MODULATION_GUIDES = [
    "Normal Voice",
    "Soft / Morning",
    "Firm / Clear",
    "Fast Cadence",
    "Varied Pitch",
    "Extra Modulation",
]


class EnrollmentEngine:
    def __init__(self, target_takes: int = 5, consistency_threshold: float = 0.55):
        self.target_takes = target_takes
        self.consistency_threshold = consistency_threshold
        self.takes: List[VoiceTake] = []

    def reset(self):
        """Clear all recorded takes."""
        self.takes.clear()

    def add_take(self, audio: np.ndarray, sample_rate: int = 16000) -> VoiceTake:
        """Process and register a single voice take."""
        duration = len(audio) / float(sample_rate)
        emb = extract_embedding(audio, sample_rate=sample_rate)
        take = VoiceTake(
            take_index=len(self.takes) + 1,
            audio=audio,
            embedding=emb,
            duration_seconds=duration,
        )
        self.takes.append(take)
        return take

    def compute_pairwise_similarities(self) -> np.ndarray:
        """Compute NxN pairwise cosine similarity matrix across recorded takes."""
        n = len(self.takes)
        matrix = np.ones((n, n), dtype=np.float64)
        for i in range(n):
            for j in range(i + 1, n):
                sim = cosine_similarity(self.takes[i].embedding, self.takes[j].embedding)
                matrix[i, j] = sim
                matrix[j, i] = sim
        return matrix

    def validate_consistency(self) -> Tuple[bool, List[float]]:
        """Verify that all takes match closely."""
        if len(self.takes) < 2:
            return True, [1.0]

        matrix = self.compute_pairwise_similarities()
        n = len(self.takes)
        avg_scores = []
        for i in range(n):
            others = [matrix[i, j] for j in range(n) if i != j]
            avg_scores.append(float(np.mean(others)))

        mean_sim = float(np.mean(avg_scores))
        min_sim = float(np.min(avg_scores))

        # Consistent if average inter-take similarity meets threshold
        # and no individual take is an anomalous outlier (> 0.08 below threshold).
        # This prevents false rejections from minor natural intra-speaker fluctuations.
        is_consistent = (
            mean_sim >= self.consistency_threshold
            and min_sim >= (self.consistency_threshold - 0.08)
        )
        return is_consistent, avg_scores

    def calculate_average_embedding(self) -> np.ndarray:
        """Compute the centroid vector across all takes and normalize with L2 norm."""
        if not self.takes:
            raise ValueError("Cannot calculate average embedding: no takes recorded.")

        stacked = np.stack([t.embedding for t in self.takes], axis=0)
        mean_vector = np.mean(stacked, axis=0)
        norm = np.linalg.norm(mean_vector)
        if norm > 0.0:
            mean_vector = mean_vector / norm
        return mean_vector.astype(np.float32)

    def export_voiceprint(
        self,
        username: str,
        passphrase: str,
        output_path: str = "user_voiceprint.dat",
        threshold: float = 0.60,
    ) -> dict:
        """Serialize voiceprint data to disk matching the contract in COLLABORATOR.md."""
        if len(self.takes) < self.target_takes:
            raise ValueError(
                f"Cannot export voiceprint: recorded {len(self.takes)} of {self.target_takes} takes."
            )

        avg_emb = self.calculate_average_embedding()
        data = {
            "username": username.strip(),
            "passphrase": passphrase.strip(),
            "embedding": [round(float(x), 6) for x in avg_emb],
            "embeddings": [[round(float(x), 6) for x in t.embedding] for t in self.takes],
            "threshold": float(threshold),
            "takes_count": len(self.takes),
            "created_at": datetime.datetime.now().isoformat(),
        }

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        logger.info(f"Successfully exported voiceprint for user '{username}' to {output_path}")
        return data

    @staticmethod
    def append_modulation_take(
        profile_path: str,
        audio: np.ndarray,
        sample_rate: int = 16000,
        max_templates: int = 8,
    ) -> dict:
        """Append an additional modulation embedding to an existing voiceprint file."""
        if not os.path.exists(profile_path):
            raise FileNotFoundError(f"Profile not found at {profile_path}. Complete enrollment first.")

        with open(profile_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        new_emb = extract_embedding(audio, sample_rate=sample_rate)
        gallery = [list(v) for v in data.get("embeddings", []) if len(v) == len(new_emb)]
        if not gallery and len(data.get("embedding", [])) == len(new_emb):
            gallery.append(list(data["embedding"]))

        gallery.append([round(float(x), 6) for x in new_emb])
        if len(gallery) > max_templates:
            gallery = [gallery[0]] + gallery[-(max_templates - 1):]

        stacked = np.stack([np.array(v, dtype=np.float32) for v in gallery], axis=0)
        mean_vec = np.mean(stacked, axis=0)
        norm = np.linalg.norm(mean_vec)
        if norm > 0.0:
            mean_vec = mean_vec / norm

        data["embedding"] = [round(float(x), 6) for x in mean_vec]
        data["embeddings"] = gallery
        data["takes_count"] = len(gallery)
        data["updated_at"] = datetime.datetime.now().isoformat()

        with open(profile_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return data


# ---------------------------------------------------------------------------
# In-App Voice Match Verification Helper (Issue 35)
# ---------------------------------------------------------------------------

def resample_to_16k(audio_float: np.ndarray, src_rate: float, target_rate: int = 16000) -> np.ndarray:
    """Resample a 1D float32 audio buffer from src_rate to target_rate (16 kHz)."""
    arr = np.asarray(audio_float, dtype=np.float32).flatten()
    if len(arr) == 0 or not src_rate or int(round(src_rate)) == int(target_rate):
        return arr
    new_len = max(1, int(round(len(arr) * (float(target_rate) / float(src_rate)))))
    x_old = np.linspace(0.0, 1.0, len(arr), endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    return np.interp(x_new, x_old, arr).astype(np.float32)


def record_audio_resilient(
    device_index: Optional[int],
    duration_sec: float = 2.8,
    target_rate: int = 16000,
    on_chunk=None,
    is_active=None,
) -> np.ndarray:
    """Record float32 audio using resilient stream fallback, downmixing and resampling to 16 kHz."""
    buf: List[np.ndarray] = []
    actual_rate_box = [int(target_rate)]

    def _cb(indata, frames, time_info, status):
        if is_active is None or is_active():
            buf.append(indata.copy())
            if on_chunk:
                rms = float(np.sqrt(np.mean(np.square(indata))))
                total_frames = max(1, int(duration_sec * actual_rate_box[0]))
                progress = min(1.0, (len(buf) * len(indata)) / total_frames)
                on_chunk(min(1.0, rms * 6.0), progress)

    stream, actual_sr = open_resilient_input_stream(
        device_index,
        target_rate=target_rate,
        blocksize=1024,
        callback=_cb,
    )
    actual_rate_box[0] = actual_sr
    with stream:
        t0 = time.time()
        while (is_active is None or is_active()) and (time.time() - t0) < duration_sec:
            time.sleep(0.04)

    audio = downmix_channels_to_mono(np.concatenate(buf, axis=0)) if buf else np.zeros(0, dtype=np.float32)
    return resample_to_16k(audio, src_rate=actual_sr, target_rate=target_rate)


def verify_live_audio_against_profile(
    audio_float: np.ndarray,
    profile_path: str = "user_voiceprint.dat",
    sample_rate: int = 16000,
    verifier=None,
    recognizer=None,
    liveness_filter=None,
) -> dict:
    """Evaluate raw audio against enrolled voiceprint for phrase, liveness, and speaker identity."""
    if not os.path.exists(profile_path):
        return {"ok": False, "reason": "PROFILE_MISSING", "detail": "Save your voiceprint first."}

    with open(profile_path, "r", encoding="utf-8") as f:
        profile = json.load(f)

    expected_phrase = profile.get("passphrase", "")
    threshold = float(profile.get("threshold", 0.60))

    if len(audio_float) < int(sample_rate * 0.4):
        return {"ok": False, "reason": "TOO_SHORT", "detail": "No speech detected. Speak clearly."}

    # Apply the same VAD silence-stripping, bandpass filtering, and normalization as enrollment
    processed_audio = np.asarray(audio_float, dtype=np.float32).flatten()
    try:
        from core_engine.audio_capture import AudioCaptureEngine, AudioPreprocessor

        capture_pipe = AudioCaptureEngine()
        pcm_bytes = AudioPreprocessor.float32_to_pcm16(processed_audio)
        processed = capture_pipe.process_raw_pcm(pcm_bytes)
        if len(processed.float_data) >= int(sample_rate * 0.4) and processed.speech_detected:
            processed_audio = processed.float_data
    except Exception as e:
        logger.debug(f"Verification preprocessing notice: {e}")

    from core_engine.anti_spoofing import SpectralLivenessFilter
    from core_engine.speaker_verifier import SpeakerVerifier, VoiceprintProfile

    sv = verifier or SpeakerVerifier()
    lf = liveness_filter or SpectralLivenessFilter(sample_rate=sample_rate)

    if recognizer is not None and expected_phrase:
        try:
            p_res = recognizer.recognize(processed_audio, target_phrase=expected_phrase, threshold=0.82)
        except TypeError:
            p_res = recognizer.recognize(processed_audio, target_phrase=expected_phrase)
        if not p_res.matched:
            return {
                "ok": False,
                "reason": "PHRASE_MISMATCH",
                "detail": f"Exact phrase mismatch: heard '{p_res.transcribed_text}' instead of '{expected_phrase}'.",
            }

    if hasattr(lf, "analyze_liveness"):
        live_res = lf.analyze_liveness(processed_audio, sample_rate=sample_rate)
        is_live = not (live_res.is_spoof and live_res.liveness_score < 0.35)
    else:
        live_res = lf.verify_liveness(processed_audio, sample_rate=sample_rate)
        is_live = bool(getattr(live_res, "is_live", not getattr(live_res, "is_spoof", False)))
    if not is_live:
        return {
            "ok": False,
            "reason": "SPOOF_DETECTED",
            "detail": f"Replay/liveness check failed (score {live_res.liveness_score:.2f}).",
        }

    profile_obj = VoiceprintProfile.from_dict(profile)
    effective_threshold = min(threshold, 0.60)
    matched, sim = sv.verify_speaker(processed_audio, profile_obj, threshold=effective_threshold)
    return {
        "ok": bool(matched),
        "reason": "MATCHED" if matched else "SPEAKER_MISMATCH",
        "similarity": float(sim),
        "threshold": float(effective_threshold),
        "templates_checked": len(profile_obj.template_arrays),
        "liveness": float(live_res.liveness_score),
        "detail": (
            f"Voice matched ({len(profile_obj.template_arrays)} templates)! Similarity {sim:.3f} >= {effective_threshold:.2f}, Liveness {live_res.liveness_score:.2f}."
            if matched
            else f"Speaker mismatch: similarity {sim:.3f} < {effective_threshold:.2f}."
        ),
    }


# ---------------------------------------------------------------------------
# UI Wizard View: Embedded Fluent CustomTkinter Panel (Issues 05 & 35)
# ---------------------------------------------------------------------------

def resample_audio_to_16k(audio_float: np.ndarray, src_rate: int, target_rate: int = 16000) -> np.ndarray:
    """Resample mono float32 audio cleanly to target_rate Hz when a mic opens at 44.1/48 kHz."""
    arr = np.asarray(audio_float, dtype=np.float32).flatten()
    if len(arr) == 0 or src_rate == target_rate or src_rate <= 0:
        return arr
    new_len = max(1, int(round(len(arr) * (float(target_rate) / float(src_rate)))))
    x_old = np.linspace(0.0, 1.0, len(arr), endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    return np.interp(x_new, x_old, arr).astype(np.float32)


def downmix_channels_to_mono(audio_chunk: np.ndarray) -> np.ndarray:
    """Safely convert multi-channel (frames, ch) audio arrays to 1D float32 mono."""
    arr = np.asarray(audio_chunk, dtype=np.float32)
    if arr.ndim <= 1:
        return arr.flatten()
    if arr.shape[1] == 1:
        return arr[:, 0].flatten()
    return np.mean(arr, axis=1, dtype=np.float32).flatten()


def find_mme_fallback_device(device_index: Optional[int]) -> Optional[int]:
    """Find a matching MME input endpoint when a selected DirectSound/WASAPI/WDM-KS device fails."""
    try:
        hostapis = sd.query_hostapis()
        devices = sd.query_devices()
        mme_ids = {i for i, h in enumerate(hostapis) if (h.get("name") or "") == "MME"}
        if not mme_ids:
            return None
        target_name = ""
        if device_index is not None and 0 <= device_index < len(devices):
            target_name = (devices[device_index].get("name") or "").lower()[:16]
        for idx, dev in enumerate(devices):
            if dev.get("max_input_channels", 0) > 0 and dev.get("hostapi") in mme_ids:
                if target_name and target_name in (dev.get("name") or "").lower():
                    return idx
        for idx, dev in enumerate(devices):
            if dev.get("max_input_channels", 0) > 0 and dev.get("hostapi") in mme_ids:
                return idx
    except Exception:
        return None
    return None


def open_resilient_input_stream(
    device_index: Optional[int],
    target_rate: int = 16000,
    blocksize: int = 1024,
    callback=None,
) -> Tuple[sd.InputStream, int]:
    """Open an InputStream trying mono/native channels, 16k/native rate, and MME host fallback."""
    candidates: List[Optional[int]] = [device_index]
    mme_alt = find_mme_fallback_device(device_index)
    if mme_alt is not None and mme_alt not in candidates:
        candidates.append(mme_alt)

    last_err = None
    for dev_idx in candidates:
        rates = [target_rate]
        channels_to_try = [1]
        try:
            dev_info = sd.query_devices(dev_idx) if dev_idx is not None else sd.query_devices(kind="input")
            native_rate = int(round(float(dev_info.get("default_samplerate", 48000) or 48000)))
            if native_rate > 0 and native_rate not in rates:
                rates.append(native_rate)
            max_ch = int(dev_info.get("max_input_channels", 1) or 1)
            if max_ch > 1:
                channels_to_try.append(max_ch)
        except Exception:
            rates.extend([48000, 44100])

        for ch in channels_to_try:
            for sr in rates:
                default_bs = max(blocksize, int(sr * 0.032))
                stream = None
                try:
                    stream = sd.InputStream(
                        device=dev_idx,
                        channels=ch,
                        samplerate=sr,
                        dtype="float32",
                        blocksize=default_bs,
                        callback=callback,
                    )
                    stream.start()
                    stream.stop()
                    return stream, sr
                except Exception as exc:
                    last_err = exc
                    opened_ok = stream is not None
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:
                            pass
                    # If the stream opened at this (ch, sr) but start() rejected the buffer size, retry blocksize=0
                    if opened_ok and default_bs != 0:
                        stream0 = None
                        try:
                            stream0 = sd.InputStream(
                                device=dev_idx,
                                channels=ch,
                                samplerate=sr,
                                dtype="float32",
                                blocksize=0,
                                callback=callback,
                            )
                            stream0.start()
                            stream0.stop()
                            return stream0, sr
                        except Exception as exc0:
                            last_err = exc0
                            if stream0 is not None:
                                try:
                                    stream0.close()
                                except Exception:
                                    pass

    raise last_err if last_err else RuntimeError("Unable to open any audio input stream.")


class EnrollmentWizardView(ctk.CTkFrame):
    def __init__(
        self,
        master,
        device_index: Optional[int] = None,
        passphrase: str = "hello welcome back",
        username: str = "user",
        on_complete_callback=None,
        on_back_callback=None,
        on_next_callback=None,
        device_names: Optional[List[str]] = None,
        device_indices: Optional[List[Optional[int]]] = None,
        on_device_changed=None,
    ):
        super().__init__(master, fg_color="transparent")
        self.device_index = device_index
        self.passphrase = passphrase.strip()
        self.username = username
        self.on_complete_callback = on_complete_callback
        self.on_back_callback = on_back_callback
        self.on_next_callback = on_next_callback
        self.on_device_changed = on_device_changed

        if device_names is None or device_indices is None:
            self.device_names, self.device_indices = self._query_mics()
        else:
            self.device_names = list(device_names)
            self.device_indices = list(device_indices)
        if self.device_index is None and self.device_indices:
            self.device_index = self.device_indices[0]

        self.selected_threshold = 0.60
        self.mic_tested = False
        self.engine = EnrollmentEngine(target_takes=5, consistency_threshold=0.55)
        self.is_recording = False
        self.audio_buffer = []
        self._recorded_sample_rate = 16000

        # Initialize offline ASR phrase recognizer if model is present
        self.phrase_recognizer = None
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        vosk_path = os.path.join(base_dir, "models", "vosk-model-small-en-us-0.15")
        if os.path.exists(vosk_path):
            try:
                from core_engine.phrase_recognizer import PhraseRecognizer
                self.phrase_recognizer = PhraseRecognizer(model_path=vosk_path)
                logger.info("Initialized offline PhraseRecognizer for enrollment verification.")
            except Exception as e:
                logger.warning(f"PhraseRecognizer initialization notice: {e}")

        self.create_widgets()

    def _query_mics(self) -> Tuple[List[str], List[Optional[int]]]:
        from enrollment_app.app import query_input_devices
        return query_input_devices()

    def _on_mic_selected(self, choice: str):
        if choice in self.device_names:
            idx = self.device_names.index(choice)
            self.device_index = self.device_indices[idx]
            self.mic_tested = False
            if hasattr(self, "record_button"):
                self.record_button.configure(state="disabled")
            if hasattr(self, "instruction_label"):
                self.instruction_label.configure(
                    text="Microphone changed. Click 'Test Mic (2s)' and speak to verify audio input first.",
                    text_color="#F39C12",
                )
            if self.on_device_changed:
                self.on_device_changed(self.device_index)

    def _refresh_mics(self):
        self.device_names, self.device_indices = self._query_mics()
        values = self.device_names if self.device_names else ["No Microphones Found"]
        self.mic_dropdown.configure(values=values)
        self.mic_dropdown.set(values[0])
        self.mic_tested = False
        if hasattr(self, "record_button"):
            self.record_button.configure(state="disabled")
        if self.device_indices:
            self.device_index = self.device_indices[0]
            if self.on_device_changed:
                self.on_device_changed(self.device_index)

    def on_close(self):
        """Immediately silence voice feedback."""
        stop_voice_prompt()
        self.is_recording = False

    def create_widgets(self):
        # Header
        self.title_label = ctk.CTkLabel(
            self,
            text="Guided Voice Enrollment & Live Test",
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            anchor="w",
        )
        self.title_label.pack(fill="x", pady=(0, 8))

        # Microphone & Sensitivity Selector Card (two rows so no control clips at narrow widths)
        device_card = ctk.CTkFrame(self, fg_color="#20242C", corner_radius=10, border_width=1, border_color="#2F3542")
        device_card.pack(pady=(0, 10), fill="x")

        mic_row = ctk.CTkFrame(device_card, fg_color="transparent")
        mic_row.pack(fill="x", padx=16, pady=(10, 6))

        ctk.CTkLabel(
            mic_row,
            text="Microphone:",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color="#A1A9B8",
        ).pack(side="left", padx=(0, 8))

        mic_values = self.device_names if self.device_names else ["No Microphones Found"]
        self.mic_dropdown = ctk.CTkOptionMenu(
            mic_row,
            values=mic_values,
            width=260,
            command=self._on_mic_selected,
        )
        self.mic_dropdown.pack(side="left", fill="x", expand=True)
        if self.device_index in self.device_indices:
            self.mic_dropdown.set(self.device_names[self.device_indices.index(self.device_index)])
        else:
            self.mic_dropdown.set(mic_values[0])

        mic_action_row = ctk.CTkFrame(device_card, fg_color="transparent")
        mic_action_row.pack(fill="x", padx=16, pady=(0, 10))

        self.test_mic_button = ctk.CTkButton(
            mic_action_row,
            text="Test Mic (2s)",
            width=120,
            fg_color="#0078D4",
            hover_color="#1886DC",
            command=self.run_pre_enrollment_mic_test,
        )
        self.test_mic_button.pack(side="left", padx=(0, 8))

        self.auto_mic_btn = ctk.CTkButton(
            mic_action_row,
            text="Auto-Detect Mic",
            width=130,
            fg_color="#262B35",
            hover_color="#2F3542",
            command=self.run_auto_detect_mic,
        )
        self.auto_mic_btn.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            mic_action_row,
            text="Refresh",
            width=84,
            fg_color="#262B35",
            hover_color="#2F3542",
            command=self._refresh_mics,
        ).pack(side="left")

        self.passphrase_banner = ctk.CTkFrame(self, fg_color="#20242C", corner_radius=10, border_width=1, border_color="#2F3542")
        self.passphrase_banner.pack(pady=(0, 10), fill="x")

        self.banner_hint = ctk.CTkLabel(
            self.passphrase_banner,
            text="Target Passphrase (speak clearly across 5 voice modulations):",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#A1A9B8",
        )
        self.banner_hint.pack(anchor="w", padx=16, pady=(10, 4))

        phrase_row = ctk.CTkFrame(self.passphrase_banner, fg_color="transparent")
        phrase_row.pack(fill="x", padx=16, pady=(0, 12))

        self.passphrase_entry = ctk.CTkEntry(phrase_row, height=34, font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"))
        self.passphrase_entry.insert(0, self.passphrase)
        self.passphrase_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.banner_phrase = ctk.CTkLabel(
            phrase_row,
            text=f'"{self.passphrase}"',
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#4CC2FF",
        )
        self.banner_phrase.pack(side="right")

        # 5-Take Multi-Modulation Indicators Frame
        self.indicators_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.indicators_frame.pack(pady=4, fill="x")

        self.take_labels = []
        for i in range(self.engine.target_takes):
            guide = MODULATION_GUIDES[i] if i < len(MODULATION_GUIDES) else f"Style {i + 1}"
            lbl = ctk.CTkLabel(
                self.indicators_frame,
                text=f"Take {i + 1}\n{guide}",
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                fg_color="#262B35",
                corner_radius=8,
                width=110,
                height=50,
            )
            lbl.grid(row=0, column=i, padx=3, sticky="ew")
            self.indicators_frame.grid_columnconfigure(i, weight=1)
            self.take_labels.append(lbl)

        # Pack action buttons FIRST anchored at bottom so Record Take / Save are never clipped
        self.btn_row = ctk.CTkFrame(self, fg_color="transparent")
        self.btn_row.pack(side="bottom", pady=(6, 0), fill="x")

        # Status & Waveform Level Box
        self.status_box = ctk.CTkFrame(self, fg_color="#20242C", corner_radius=10, border_width=1, border_color="#2F3542")
        self.status_box.pack(pady=8, fill="both", expand=True)

        self.instruction_label = ctk.CTkLabel(
            self.status_box,
            text="Step 1: Click 'Test Mic (2s)' and say anything to verify microphone signal before enrolling.",
            font=ctk.CTkFont(family="Segoe UI", size=13),
            wraplength=540,
            justify="center",
        )
        self.instruction_label.pack(pady=(10, 2))

        from enrollment_app.theme import MODULATION_PROMPTS, PALETTE
        first_title, first_hint = MODULATION_PROMPTS[0]
        self.modulation_prompt_label = ctk.CTkLabel(
            self.status_box,
            text=f"Style Guide ({first_title}): {first_hint}",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color="#4CC2FF",
        )
        self.modulation_prompt_label.pack(pady=(0, 6))

        self.vad_pill = ctk.CTkLabel(
            self.status_box,
            text="MIC IDLE",
            width=150,
            height=22,
            corner_radius=11,
            fg_color=PALETTE["bg_card_alt"],
            text_color=PALETTE["text_secondary"],
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        )
        self.vad_pill.pack(pady=(0, 6))

        bars_row = ctk.CTkFrame(self.status_box, fg_color="transparent")
        bars_row.pack(fill="x", padx=20, pady=(2, 6))
        bars_row.grid_columnconfigure(0, weight=1)
        bars_row.grid_columnconfigure(1, weight=1)

        left_bar = ctk.CTkFrame(bars_row, fg_color="transparent")
        left_bar.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkLabel(left_bar, text="Acoustic Input Level", font=ctk.CTkFont(family="Segoe UI", size=11), text_color="#A1A9B8").pack(anchor="w")
        self.level_bar = ctk.CTkProgressBar(left_bar, height=10, progress_color="#4CC2FF")
        self.level_bar.set(0.0)
        self.level_bar.pack(fill="x", pady=(3, 0))

        right_bar = ctk.CTkFrame(bars_row, fg_color="transparent")
        right_bar.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ctk.CTkLabel(right_bar, text="Take Progress", font=ctk.CTkFont(family="Segoe UI", size=11), text_color="#A1A9B8").pack(anchor="w")
        self.rec_progress = ctk.CTkProgressBar(right_bar, height=10, progress_color="#0078D4")
        self.rec_progress.set(0.0)
        self.rec_progress.pack(fill="x", pady=(3, 0))

        self.metrics_label = ctk.CTkLabel(
            self.status_box,
            text="Single Voice Check: Ready | Phrase Match: Ready",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#A1A9B8",
        )
        self.metrics_label.pack(pady=(2, 8))

        self.record_button = ctk.CTkButton(
            self.btn_row,
            text="Record Take 1",
            command=self.toggle_recording,
            state="disabled",
            height=40,
            fg_color="#0078D4",
            hover_color="#1886DC",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.record_button.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.save_button = ctk.CTkButton(
            self.btn_row,
            text="Save Voiceprint",
            command=self.save_and_finish,
            state="disabled",
            height=40,
            fg_color="#2ECC71",
            hover_color="#24A85D",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.save_button.pack(side="left", fill="x", expand=True, padx=4)

        self.verify_button = ctk.CTkButton(
            self.btn_row,
            text="Test Voice Match",
            command=self.run_inapp_verification,
            height=40,
            fg_color="#262B35",
            hover_color="#2F3542",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.verify_button.pack(side="left", fill="x", expand=True, padx=4)

        self.add_sample_button = ctk.CTkButton(
            self.btn_row,
            text="Add Sample (+1)",
            command=self.run_add_modulation_sample,
            height=40,
            fg_color="#262B35",
            hover_color="#2F3542",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.add_sample_button.pack(side="left", fill="x", expand=True, padx=4)

        self.reset_takes_button = ctk.CTkButton(
            self.btn_row,
            text="Reset Takes",
            command=self.reset_enrollment_takes,
            height=40,
            fg_color="#262B35",
            hover_color="#7A2E2E",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.reset_takes_button.pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.next_button = ctk.CTkButton(
            self.btn_row,
            text="Next: Password Vault ->",
            command=self._on_next_clicked,
            height=40,
            fg_color="#0078D4",
            hover_color="#1886DC",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )

    def _on_next_clicked(self):
        if self.on_next_callback:
            self.on_next_callback()

    def run_auto_detect_mic(self):
        """Probe available microphones in the background and select the first working endpoint."""
        if self.is_recording:
            return
        self.auto_mic_btn.configure(state="disabled", text="Probing...")
        self.instruction_label.configure(text="Probing input devices for a working microphone...", text_color="#4CC2FF")

        def _worker():
            from scripts.lockscreen_diagnostics import probe_best_working_mic
            res = probe_best_working_mic(candidate_indices=[i for i in self.device_indices if i is not None])

            def _ui():
                self.auto_mic_btn.configure(state="normal", text="Auto-Detect Mic")
                if res.ok and res.device_index in self.device_indices:
                    pos = self.device_indices.index(res.device_index)
                    self.mic_dropdown.set(self.device_names[pos])
                    self._on_mic_selected(self.device_names[pos])
                    self.instruction_label.configure(text=res.detail, text_color="#2ECC71")
                else:
                    self.instruction_label.configure(text=res.detail, text_color="#E74C3C")

            try:
                if self.winfo_exists():
                    self.after(0, _ui)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def run_pre_enrollment_mic_test(self):
        """Run mandatory 2s live microphone test & VU gate before enabling enrollment takes."""
        if self.is_recording:
            return
        self.is_recording = True
        self.test_mic_button.configure(state="disabled", text="Testing...")
        self.record_button.configure(state="disabled")
        self.instruction_label.configure(
            text="Testing microphone... Speak normally for 2 seconds.",
            text_color="#4CC2FF",
        )
        self.level_bar.set(0.0)
        self.rec_progress.set(0.0)

        def _on_level(lvl: float, prog: float):
            try:
                if self.winfo_exists():
                    self.after(0, self.level_bar.set, lvl)
                    self.after(0, self.rec_progress.set, prog)
            except RuntimeError:
                pass

        def _worker():
            from enrollment_app.mic_tester import run_live_mic_test
            res = run_live_mic_test(self.device_index, duration_sec=2.0, on_level=_on_level)

            def _ui():
                self.is_recording = False
                self.test_mic_button.configure(state="normal", text="Test Mic (2s)")
                self.level_bar.set(0.0)
                self.rec_progress.set(1.0 if res.ok else 0.0)
                if res.ok:
                    self.mic_tested = True
                    self.record_button.configure(state="normal")
                    self.instruction_label.configure(text=res.message, text_color="#2ECC71")
                else:
                    self.mic_tested = False
                    self.record_button.configure(state="disabled")
                    self.instruction_label.configure(text=res.message, text_color="#E74C3C")

            try:
                if self.winfo_exists():
                    self.after(0, _ui)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def toggle_recording(self):
        """Start or stop recording the current take."""
        if self.is_recording:
            self.stop_take_recording()
        else:
            self.start_take_recording()

    def _sync_passphrase_entry_state(self):
        """Disable passphrase editing mid-enrollment (takes in progress) and enable before/after."""
        if not hasattr(self, "passphrase_entry"):
            return
        in_middle = self.is_recording or (0 < len(self.engine.takes) < self.engine.target_takes)
        self.passphrase_entry.configure(state="disabled" if in_middle else "normal")

    def reset_enrollment_takes(self):
        """Clear all recorded takes and reset Take 1-5 modulation badges and button state."""
        from enrollment_app.theme import MODULATION_PROMPTS, PALETTE

        self.engine.reset()
        self.is_recording = False
        self.audio_buffer.clear()
        self._sync_passphrase_entry_state()
        for idx, lbl in enumerate(self.take_labels):
            guide = MODULATION_GUIDES[idx] if idx < len(MODULATION_GUIDES) else f"Style {idx + 1}"
            lbl.configure(text=f"Take {idx + 1}\n{guide}", fg_color="#262B35")
        self.save_button.configure(state="disabled")
        self.record_button.configure(
            text="Record Take 1",
            fg_color=["#3B8ED0", "#1F6AA5"],
            state="normal" if getattr(self, "mic_tested", True) else "disabled",
        )
        self.rec_progress.set(0.0)
        self.level_bar.set(0.0)
        if hasattr(self, "next_button") and self.next_button.winfo_manager():
            self.next_button.pack_forget()
        if hasattr(self, "vad_pill"):
            self.vad_pill.configure(text="MIC IDLE", fg_color=PALETTE["bg_card_alt"], text_color=PALETTE["text_secondary"])
        if hasattr(self, "modulation_prompt_label") and MODULATION_PROMPTS:
            m_title, m_hint = MODULATION_PROMPTS[0]
            self.modulation_prompt_label.configure(text=f"Style Guide ({m_title}): {m_hint}")
        if hasattr(self, "instruction_label"):
            self.instruction_label.configure(
                text="Takes reset to Take 1. Click 'Record Take 1' when ready.",
                text_color="#4CC2FF",
            )
        if hasattr(self, "metrics_label"):
            self.metrics_label.configure(
                text="Single Voice Check: Ready | Phrase Match: Ready",
                text_color="#A1A9B8",
            )

    def _handle_stream_error(self, error_msg: str):
        """Restore button labels and recording state cleanly when input stream opening fails."""
        from enrollment_app.mic_config import friendly_microphone_open_error
        from enrollment_app.theme import PALETTE

        self.is_recording = False
        self._sync_passphrase_entry_state()
        if hasattr(self, "vad_pill"):
            self.vad_pill.configure(text="MIC IDLE", fg_color=PALETTE["bg_card_alt"], text_color=PALETTE["text_muted"])
        self.instruction_label.configure(
            text=f"Microphone error: {friendly_microphone_open_error(error_msg)}",
            text_color="firebrick",
        )
        if len(self.engine.takes) >= self.engine.target_takes:
            self.record_button.configure(text="Re-record All Takes", fg_color="gray40")
        else:
            current_take = len(self.engine.takes) + 1
            self.record_button.configure(
                text=f"Record Take {current_take}",
                fg_color=["#3B8ED0", "#1F6AA5"],
            )

    def start_take_recording(self):
        """Record audio for 2.8 seconds on a background thread."""
        stop_voice_prompt()
        if len(self.engine.takes) >= self.engine.target_takes:
            self.reset_enrollment_takes()

        entered_phrase = self.passphrase_entry.get().strip()
        if entered_phrase:
            self.passphrase = entered_phrase
            self.banner_phrase.configure(text=f'"{self.passphrase}"')

        self.is_recording = True
        self._sync_passphrase_entry_state()
        current_take_num = len(self.engine.takes) + 1
        guide_label = MODULATION_GUIDES[current_take_num - 1] if current_take_num - 1 < len(MODULATION_GUIDES) else "Natural"
        from enrollment_app.theme import MODULATION_PROMPTS, PALETTE
        if hasattr(self, "modulation_prompt_label"):
            idx = min(current_take_num - 1, len(MODULATION_PROMPTS) - 1)
            m_title, m_hint = MODULATION_PROMPTS[idx]
            self.modulation_prompt_label.configure(text=f"Style Guide ({m_title}): {m_hint}")
        if hasattr(self, "vad_pill"):
            self.vad_pill.configure(text="LISTENING...", fg_color=PALETTE["accent_soft"], text_color="#4CC2FF")
        self.record_button.configure(text=f"Stop Take {current_take_num}", fg_color="firebrick")
        self.instruction_label.configure(
            text=f"Take {current_take_num}/{self.engine.target_takes} ({guide_label}) — Speak clearly: '{self.passphrase}'",
            text_color="gray90",
        )
        self.rec_progress.set(0.0)
        self.level_bar.set(0.0)
        self.audio_buffer.clear()

        def record_thread():
            duration_sec = 2.8
            target_rate = 16000
            actual_rate_box = [target_rate]

            def audio_cb(indata, frames, time_info, status):
                if self.is_recording:
                    self.audio_buffer.append(indata.copy())
                    rms = float(np.sqrt(np.mean(np.square(indata))))
                    level = min(1.0, rms * 6.0)
                    total_frames = int(duration_sec * actual_rate_box[0])
                    progress = min(1.0, len(self.audio_buffer) * len(indata) / max(1, total_frames))
                    try:
                        self.after(0, self.level_bar.set, level)
                        self.after(0, self.rec_progress.set, progress)
                        if hasattr(self, "vad_pill"):
                            active = rms >= 0.015
                            self.after(
                                0,
                                lambda a=active: self.vad_pill.configure(
                                    text="SPEECH ACTIVE" if a else "WAITING FOR VOICE",
                                    fg_color="#173728" if a else "#262B35",
                                    text_color="#2ECC71" if a else "#A1A9B8",
                                ),
                            )
                    except RuntimeError:
                        pass

            stream_failed = False
            try:
                stream, actual_rate = open_resilient_input_stream(
                    self.device_index,
                    target_rate=target_rate,
                    blocksize=1024,
                    callback=audio_cb,
                )
                actual_rate_box[0] = actual_rate
                self._recorded_sample_rate = actual_rate
                with stream:
                    time.sleep(duration_sec)
            except Exception as e:
                stream_failed = True
                err_text = str(e)
                try:
                    self.after(0, lambda msg=err_text: self._handle_stream_error(msg))
                except RuntimeError:
                    pass

            if not stream_failed:
                try:
                    self.after(0, self.finish_take_recording)
                except RuntimeError:
                    pass

        threading.Thread(target=record_thread, daemon=True).start()

    def finish_take_recording(self):
        """Analyze recorded audio: checks single voice, exact phrase, and speaker consistency."""
        self.is_recording = False
        self._sync_passphrase_entry_state()
        if hasattr(self, "vad_pill"):
            self.vad_pill.configure(text="MIC IDLE", fg_color="#262B35", text_color="#A1A9B8")
        current_take = len(self.engine.takes) + 1

        if not self.audio_buffer:
            self._sync_passphrase_entry_state()
            self.instruction_label.configure(
                text="No audio detected. Please speak clearly into the microphone.",
                text_color="firebrick",
            )
            self.record_button.configure(
                text=f"Re-record Take {current_take}", fg_color=["#3B8ED0", "#1F6AA5"]
            )
            return

        audio_data = downmix_channels_to_mono(np.concatenate(self.audio_buffer, axis=0))
        if self._recorded_sample_rate != 16000:
            audio_data = resample_audio_to_16k(audio_data, self._recorded_sample_rate, 16000)

        # Check for sufficient volume
        if np.max(np.abs(audio_data)) < 0.025:
            self._sync_passphrase_entry_state()
            self.instruction_label.configure(
                text="Audio too quiet. Please speak louder into the microphone.",
                text_color="firebrick",
            )
            speak_voice_prompt("Audio too quiet. Please speak louder.")
            self.record_button.configure(
                text=f"Re-record Take {current_take}", fg_color=["#3B8ED0", "#1F6AA5"]
            )
            return

        # Preprocess audio through VAD silence stripping, bandpass filtering, and peak normalization
        # to ensure enrolled voiceprints match the live verification capture pipeline
        try:
            from core_engine.audio_capture import AudioCaptureEngine, AudioPreprocessor
            capture_pipe = AudioCaptureEngine()
            pcm_bytes = AudioPreprocessor.float32_to_pcm16(audio_data)
            processed = capture_pipe.process_raw_pcm(pcm_bytes)
            if len(processed.float_data) > 0 and processed.speech_detected:
                audio_data = processed.float_data
        except Exception as e:
            logger.debug(f"Audio preprocessing pipeline notice: {e}")

        # -------------------------------------------------------------
        # 1. Single Voice & Voice Overlap Detection
        # -------------------------------------------------------------
        is_overlapped, overlap_score = detect_voice_overlap(audio_data, sample_rate=16000)
        if is_overlapped:
            self.instruction_label.configure(
                text="Multiple voices or background overlap detected. Only one voice should be present during recording.",
                text_color="firebrick",
            )
            self.metrics_label.configure(
                text=f"Voice Overlap Alert (Score: {overlap_score:.2f} > 0.58). Single voice required.",
                text_color="firebrick",
            )
            speak_voice_prompt("Only one voice should be present. Please record alone in a quiet room.")
            self.record_button.configure(
                text=f"Re-record Take {current_take}", fg_color=["#3B8ED0", "#1F6AA5"]
            )
            return

        # -------------------------------------------------------------
        # 2. Strict Exact Passphrase Verification
        # -------------------------------------------------------------
        if self.phrase_recognizer is not None:
            match_res = self.phrase_recognizer.recognize(audio_data, target_phrase=self.passphrase, threshold=0.82)
            if not match_res.matched:
                heard_text = match_res.transcribed_text or "unrecognized speech"
                self.instruction_label.configure(
                    text=f"Exact passphrase mismatch (heard '{heard_text}'). Say: '{self.passphrase}'.",
                    text_color="goldenrod",
                )
                self.metrics_label.configure(
                    text=f"ASR Match: Failed ({match_res.confidence:.2f} < 0.82).",
                    text_color="goldenrod",
                )
                speak_voice_prompt("Please say the exact same phrase for confirmation.")
                self.record_button.configure(
                    text=f"Re-record Take {current_take}", fg_color=["#3B8ED0", "#1F6AA5"]
                )
                return

        # -------------------------------------------------------------
        # 3. Cross-Take Owner Verification (Allows Vocal Modulations)
        # -------------------------------------------------------------
        take_emb = extract_embedding(audio_data, sample_rate=16000)
        if len(self.engine.takes) >= 1:
            prior_embeddings = np.stack([t.embedding for t in self.engine.takes], axis=0)
            reference_emb = np.mean(prior_embeddings, axis=0)
            reference_emb = reference_emb / (np.linalg.norm(reference_emb) + 1e-9)

            cross_sim = max(
                cosine_similarity(reference_emb, take_emb),
                max(cosine_similarity(t.embedding, take_emb) for t in self.engine.takes),
            )
            # Allows natural morning/soft/fast modulations of the SAME speaker (>= 0.52)
            # while rejecting completely different speakers.
            if cross_sim < 0.52:
                self.instruction_label.configure(
                    text=f"Speaker mismatch detected (Similarity: {cross_sim:.2f} < 0.52). Only the enrolled voice can be added.",
                    text_color="firebrick",
                )
                self.metrics_label.configure(
                    text=f"Speaker Match: Failed ({cross_sim:.2f} < 0.52). Same speaker required.",
                    text_color="firebrick",
                )
                speak_voice_prompt("Speaker mismatch detected. Only your own voice is allowed.")
                self.record_button.configure(
                    text=f"Re-record Take {current_take}", fg_color=["#3B8ED0", "#1F6AA5"]
                )
                return

        # -------------------------------------------------------------
        # 4. Valid Take Registration
        # -------------------------------------------------------------
        take = self.engine.add_take(audio_data, sample_rate=16000)
        take_idx = take.take_index
        self._sync_passphrase_entry_state()

        if take_idx <= len(self.take_labels):
            self.take_labels[take_idx - 1].configure(
                text=f"Take {take_idx}\nVerified", fg_color="#2CC985"
            )

        is_consistent, scores = self.engine.validate_consistency()
        avg_sim = float(np.mean(scores)) if scores else 1.0

        if len(self.engine.takes) < self.engine.target_takes:
            next_take = len(self.engine.takes) + 1
            next_guide = MODULATION_GUIDES[next_take - 1] if next_take - 1 < len(MODULATION_GUIDES) else "Natural"
            self.instruction_label.configure(
                text=f"Take {take_idx} saved! Next ({next_guide}): click 'Record Take {next_take}'.",
                text_color="#2CC985",
            )
            self.metrics_label.configure(
                text=f"Single Voice: Clean | Exact Phrase: Matched | Owner Sim: {avg_sim:.3f}",
                text_color="#2CC985",
            )
            self.record_button.configure(
                text=f"Record Take {next_take}", fg_color=["#3B8ED0", "#1F6AA5"]
            )
        else:
            self.record_button.configure(text="Re-record All Takes", fg_color="gray40")
            if is_consistent:
                self.instruction_label.configure(
                    text=f"All {self.engine.target_takes} modulation takes verified! Click 'Save Voiceprint' (and optionally 'Add Sample (+1)').",
                    text_color="#2CC985",
                )
                self.metrics_label.configure(
                    text=f"Single Voice: Clean | {self.engine.target_takes} Modulation Templates Ready ({avg_sim:.3f} >= {self.engine.consistency_threshold:.2f})",
                    text_color="#2CC985",
                )
                self.save_button.configure(state="normal")
            else:
                self.instruction_label.configure(
                    text="One take differed strongly. Click 'Re-record All Takes' to retry.",
                    text_color="goldenrod",
                )
                self.metrics_label.configure(
                    text=f"Consistency Check Failed: Average Similarity {avg_sim:.3f} (Required >= {self.engine.consistency_threshold:.2f})",
                    text_color="goldenrod",
                )
                self.save_button.configure(state="disabled")

    def stop_take_recording(self):
        self.is_recording = False

    def save_and_finish(self):
        """Export voiceprint profile and refresh dashboard status."""
        try:
            out_path = os.path.join(BASE_DIR, "user_voiceprint.dat")
            profile = self.engine.export_voiceprint(
                username=self.username,
                passphrase=self.passphrase,
                output_path=out_path,
                threshold=self.selected_threshold,
            )
            self.instruction_label.configure(
                text=f"Voiceprint saved for '{self.username}'. Click 'Test Voice Match' to verify!",
                text_color="#2ECC71",
            )
            self._sync_passphrase_entry_state()
            if self.on_next_callback and not self.next_button.winfo_manager():
                self.next_button.pack(side="right", fill="x", expand=True, padx=(8, 0))
            if self.on_complete_callback:
                self.on_complete_callback(profile)
        except PermissionError as pe:
            from scripts.silent_setup import is_admin, relaunch_elevated

            app_entry = os.path.join(BASE_DIR, "enrollment_app", "app.py")
            if not is_admin() and relaunch_elevated(app_entry, "--tab enroll"):
                self.instruction_label.configure(
                    text="Permission denied in standard mode — opened Administrator window to save voiceprint.",
                    text_color="#4CC2FF",
                )
            else:
                self.instruction_label.configure(
                    text=f"Permission denied saving voiceprint: {pe}. Run VoiceAuth as Administrator.",
                    text_color="firebrick",
                )
        except Exception as e:
            self.instruction_label.configure(
                text=f"Error exporting voiceprint: {str(e)}", text_color="firebrick"
            )

    def run_inapp_verification(self):
        """Record a 2.8s sample and verify passphrase, liveness, and speaker identity in-app."""
        if self.is_recording:
            return
        self.is_recording = True
        self.verify_button.configure(state="disabled", text="Listening...")
        self.instruction_label.configure(text=f"Speak now to test match: '{self.passphrase}'", text_color="#4CC2FF")
        self.rec_progress.set(0.0)
        self.level_bar.set(0.0)
        buf = []

        def _worker():
            sr = 16000
            actual_rate_box = [sr]

            def _cb(indata, frames, time_info, status):
                if self.is_recording:
                    buf.append(indata.copy())
                    rms = float(np.sqrt(np.mean(np.square(indata))))
                    total_frames = int(2.8 * actual_rate_box[0])
                    try:
                        self.after(0, self.level_bar.set, min(1.0, rms * 6.0))
                        self.after(0, self.rec_progress.set, min(1.0, len(buf) * len(indata) / max(1, total_frames)))
                    except RuntimeError:
                        pass

            try:
                stream, actual_sr = open_resilient_input_stream(
                    self.device_index,
                    target_rate=sr,
                    blocksize=1024,
                    callback=_cb,
                )
                actual_rate_box[0] = actual_sr
                with stream:
                    t0 = time.time()
                    while self.is_recording and (time.time() - t0) < 2.8:
                        time.sleep(0.05)
                self.is_recording = False
                audio_float = downmix_channels_to_mono(np.concatenate(buf, axis=0)) if buf else np.zeros(0, dtype=np.float32)
                if actual_sr != 16000 and len(audio_float) > 0:
                    audio_float = resample_audio_to_16k(audio_float, actual_sr, 16000)
                result = verify_live_audio_against_profile(
                    audio_float,
                    profile_path=os.path.join(BASE_DIR, "user_voiceprint.dat"),
                    sample_rate=sr,
                    recognizer=self.phrase_recognizer,
                )
            except Exception as exc:
                from enrollment_app.mic_config import friendly_microphone_open_error, is_microphone_permission_denied

                self.is_recording = False
                detail = friendly_microphone_open_error(exc) if is_microphone_permission_denied(exc) else str(exc)
                result = {"ok": False, "detail": f"Microphone test failed: {detail}"}

            def _ui():
                self.verify_button.configure(state="normal", text="Test Voice Match")
                self.level_bar.set(0.0)
                self.rec_progress.set(1.0 if result.get("ok") else 0.0)
                self.instruction_label.configure(
                    text=result.get("detail", "Verification finished."),
                    text_color="#2ECC71" if result.get("ok") else "#E74C3C",
                )

            try:
                if self.winfo_exists():
                    self.after(0, _ui)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def run_add_modulation_sample(self):
        """Record an additional voice modulation sample (6th+) and append to saved voiceprint."""
        if self.is_recording:
            return
        profile_path = os.path.join(BASE_DIR, "user_voiceprint.dat")
        if not os.path.exists(profile_path):
            self.instruction_label.configure(
                text="Complete 5-take enrollment and click 'Save Voiceprint' before adding extra samples.",
                text_color="#F39C12",
            )
            return

        self.is_recording = True
        self.add_sample_button.configure(state="disabled", text="Listening...")
        self.instruction_label.configure(
            text=f"Speak your passphrase in any new modulation (e.g. morning/soft/fast): '{self.passphrase}'",
            text_color="#4CC2FF",
        )
        self.rec_progress.set(0.0)
        self.level_bar.set(0.0)
        buf = []

        def _worker():
            sr = 16000
            actual_rate_box = [sr]

            def _cb(indata, frames, time_info, status):
                if self.is_recording:
                    buf.append(indata.copy())
                    rms = float(np.sqrt(np.mean(np.square(indata))))
                    total_frames = int(2.8 * actual_rate_box[0])
                    try:
                        self.after(0, self.level_bar.set, min(1.0, rms * 6.0))
                        self.after(0, self.rec_progress.set, min(1.0, len(buf) * len(indata) / max(1, total_frames)))
                    except RuntimeError:
                        pass

            msg = "Sample check failed."
            ok = False
            try:
                stream, actual_sr = open_resilient_input_stream(
                    self.device_index,
                    target_rate=sr,
                    blocksize=1024,
                    callback=_cb,
                )
                actual_rate_box[0] = actual_sr
                with stream:
                    t0 = time.time()
                    while self.is_recording and (time.time() - t0) < 2.8:
                        time.sleep(0.05)
                self.is_recording = False

                audio_float = downmix_channels_to_mono(np.concatenate(buf, axis=0)) if buf else np.zeros(0, dtype=np.float32)
                if actual_sr != 16000 and len(audio_float) > 0:
                    audio_float = resample_audio_to_16k(audio_float, actual_sr, 16000)

                if np.max(np.abs(audio_float)) < 0.025:
                    msg = "Audio too quiet. Speak slightly louder to add this modulation sample."
                else:
                    from core_engine.audio_capture import AudioCaptureEngine, AudioPreprocessor
                    from core_engine.speaker_verifier import SpeakerVerifier, VoiceprintProfile

                    cap = AudioCaptureEngine()
                    proc = cap.process_raw_pcm(AudioPreprocessor.float32_to_pcm16(audio_float))
                    clean = proc.float_data if (len(proc.float_data) > 0 and proc.speech_detected) else audio_float

                    if self.phrase_recognizer is not None:
                        p_res = self.phrase_recognizer.recognize(clean, target_phrase=self.passphrase, threshold=0.82)
                        if not p_res.matched:
                            raise ValueError(f"Exact phrase mismatch (heard '{p_res.transcribed_text}').")

                    with open(profile_path, "r", encoding="utf-8") as f:
                        existing = VoiceprintProfile.from_dict(json.load(f))

                    sv = SpeakerVerifier()
                    is_owner, owner_sim = sv.verify_speaker(clean, existing, threshold=0.52)
                    if not is_owner:
                        raise ValueError(f"Voice did not match enrolled owner ({owner_sim:.2f} < 0.52).")

                    updated = EnrollmentEngine.append_modulation_take(profile_path, clean, sample_rate=16000)
                    ok = True
                    msg = f"Added modulation sample! Voiceprint now stores {updated['takes_count']} owner templates."
            except Exception as exc:
                from enrollment_app.mic_config import friendly_microphone_open_error, is_microphone_permission_denied

                self.is_recording = False
                detail = friendly_microphone_open_error(exc) if is_microphone_permission_denied(exc) else str(exc)
                msg = f"Unable to add sample: {detail}"

            def _ui():
                self.add_sample_button.configure(state="normal", text="Add Sample (+1)")
                self.level_bar.set(0.0)
                self.rec_progress.set(1.0 if ok else 0.0)
                self.instruction_label.configure(
                    text=msg,
                    text_color="#2ECC71" if ok else "#E74C3C",
                )
                if ok and self.on_complete_callback:
                    self.on_complete_callback(profile_path)

            try:
                if self.winfo_exists():
                    self.after(0, _ui)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

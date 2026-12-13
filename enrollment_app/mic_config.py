"""
enrollment_app/mic_config.py - Persist Tested Working Microphone Profile (Issue 53)
Stores and restores verified microphone selection, Host API, and sample rate across
Overview, Enroll Voice, and Repair & Settings views.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import asdict, dataclass
from typing import List, Optional, Union

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG_PATH = os.path.join(BASE_DIR, "mic_config.json")


# Windows 11 Privacy Settings deep link for the microphone page (Issue 184).
WINDOWS_MICROPHONE_SETTINGS_URI = "ms-settings:privacy-microphone"

MICROPHONE_ACCESS_DENIED_MESSAGE = (
    "Windows blocked microphone access for desktop apps. "
    "Open Settings > Privacy & security > Microphone, turn on Microphone access "
    "and allow desktop apps to access your microphone, then restart VoiceAuth and try again."
)

_MIC_PERMISSION_DENIED_TEXT = (
    "permission denied",
    "access denied",
    "access is denied",
    "accessdenied",
    "0x80070005",  # E_ACCESSDENIED
    "-2147418113",  # E_ACCESSDENIED as signed HRESULT
    "2147549183",  # E_ACCESSDENIED as unsigned HRESULT
    "0x8889000a",  # AUDCLNT_E_ACCESSDENIED (WASAPI)
    "not permitted",
)


def is_microphone_permission_denied(error: Union[BaseException, str, None]) -> bool:
    """Return True when a microphone-open failure looks like OS permission denial.

    Accepts an exception instance or plain error text so every capture path
    (device enumeration, stream open, live mic test) can share one check.
    Never raises.
    """
    if error is None:
        return False
    if isinstance(error, PermissionError):
        return True
    type_name = type(error).__name__.lower() if not isinstance(error, str) else ""
    if "permissiondenied" in type_name or "accessdenied" in type_name:
        return True
    if not isinstance(error, str):
        # Win32 E_ACCESSDENIED surfaces as errno/winerror 5 (or EPERM/EACCES).
        if getattr(error, "winerror", None) in (5, 0x80070005, -2147418113):
            return True
        if getattr(error, "errno", None) in (1, 5, 13):
            return True
    text = (error if isinstance(error, str) else str(error)).lower()
    if any(pattern in text for pattern in _MIC_PERMISSION_DENIED_TEXT):
        return True
    # WASAPI/PortAudio wording that mentions the mic being blocked or disallowed.
    if "microphone" in text and any(word in text for word in ("blocked", "denied", "not allowed", "disabled")):
        return True
    return "privacy" in text and ("microphone" in text or "access" in text)


def friendly_microphone_open_error(error: Union[BaseException, str, None] = None) -> str:
    """Return a user-facing message for a microphone-open failure (no traceback text)."""
    if is_microphone_permission_denied(error):
        return MICROPHONE_ACCESS_DENIED_MESSAGE
    if error:
        return (
            f"Unable to open microphone ({error}). "
            "Please pick another device, or check that no other app is using it, then try again."
        )
    return "Unable to open microphone. Select another microphone device, then try again."


# Shorter alias used by the enrollment UI error handlers.
format_microphone_open_error = friendly_microphone_open_error


def open_windows_microphone_settings() -> bool:
    """Open Settings > Privacy & security > Microphone on Windows. Never raises."""
    if os.name != "nt":
        return False
    try:
        startfile = getattr(os, "startfile", None)
        if startfile is not None:
            startfile(WINDOWS_MICROPHONE_SETTINGS_URI)
            return True
    except Exception:
        pass
    try:
        subprocess.Popen(["start", "", WINDOWS_MICROPHONE_SETTINGS_URI], shell=True)
        return True
    except Exception:
        return False


@dataclass
class MicProfile:
    device_index: Optional[int]
    device_label: str
    host_api: str = ""
    sample_rate: int = 16000
    tested_ok: bool = False


def save_mic_profile(profile: MicProfile, config_path: str = DEFAULT_CONFIG_PATH) -> str:
    """Persist tested microphone profile JSON cleanly to disk."""
    os.makedirs(os.path.dirname(os.path.abspath(config_path)), exist_ok=True)
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(asdict(profile), f, indent=2)
    return config_path


def load_mic_profile(config_path: str = DEFAULT_CONFIG_PATH) -> Optional[MicProfile]:
    """Load persisted microphone profile if present and valid."""
    if not os.path.isfile(config_path):
        return None
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return MicProfile(
            device_index=data.get("device_index"),
            device_label=str(data.get("device_label", "")),
            host_api=str(data.get("host_api", "")),
            sample_rate=int(data.get("sample_rate", 16000) or 16000),
            tested_ok=bool(data.get("tested_ok", False)),
        )
    except Exception:
        return None


def resolve_preferred_device_index(
    device_names: List[str],
    device_indices: List[Optional[int]],
    config_path: str = DEFAULT_CONFIG_PATH,
) -> Optional[int]:
    """Match saved microphone label or index against current system device lists."""
    if not device_indices:
        return None
    saved = load_mic_profile(config_path=config_path)
    if saved is None:
        return device_indices[0]

    if saved.device_label:
        clean_saved = saved.device_label.split("] ", 1)[-1].lower()[:24]
        for label, idx in zip(device_names, device_indices):
            if clean_saved and clean_saved in label.lower():
                return idx

    if saved.device_index in device_indices:
        return saved.device_index
    return device_indices[0]

"""
enrollment_app/app.py - Unified Windows 11 Fluent Desktop Application (Issue 32)
Provides a sidebar-navigated desktop shell (Overview, Setup, Enroll Voice, Security, Settings)
with live pre-flight diagnostics and zero terminal chrome for end users.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import customtkinter as ctk
import sounddevice as sd

from enrollment_app.theme import PALETTE, font
from scripts.lockscreen_diagnostics import DiagnosticsReport, run_preflight_diagnostics

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")


NAV_ITEMS: List[Tuple[str, str]] = [
    ("overview", "Overview"),
    ("setup", "One-Click Setup"),
    ("enroll", "Enroll Voice"),
    ("security", "Password Vault"),
    ("settings", "Repair & Settings"),
]


def _hostapi_priority(api_name: str) -> int:
    upper = (api_name or "").upper()
    if "WASAPI" in upper:
        return 0
    if "MME" in upper:
        return 1
    if "DIRECTSOUND" in upper:
        return 2
    if "WDM-KS" in upper:
        return 3
    return 4


def _short_api_tag(api_name: str) -> str:
    upper = (api_name or "").upper()
    if "WASAPI" in upper:
        return "WASAPI"
    if "MME" in upper:
        return "MME"
    if "DIRECTSOUND" in upper:
        return "DirectSound"
    if "WDM-KS" in upper:
        return "WDM-KS"
    return api_name.strip()


def list_all_input_devices(
    devices: List[dict],
    hostapis: Optional[List[dict]] = None,
    default_idx: Optional[int] = None,
) -> Tuple[List[str], List[Optional[int]]]:
    """Enumerate ALL active input microphones with Host API and sample rate tags, sorted by reliability."""
    api_names = {i: (api.get("name") or "") for i, api in enumerate(hostapis or [])}
    entries = []
    for idx, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) <= 0:
            continue
        api_name = api_names.get(dev.get("hostapi"), "")
        name = (dev.get("name") or f"Microphone {idx}").strip()
        sr = float(dev.get("default_samplerate") or 0.0)
        rate_str = f"{sr / 1000.0:.1f}kHz".replace(".0kHz", "kHz") if sr > 0 else ""
        api_tag = _short_api_tag(api_name)
        meta_parts = [p for p in (api_tag, rate_str) if p]
        meta = f" ({' | '.join(meta_parts)})" if meta_parts else ""
        default_tag = " [Default]" if idx == default_idx else ""
        entries.append((_hostapi_priority(api_name), idx, f"[{idx}] {name}{meta}{default_tag}"))

    entries.sort(key=lambda item: (item[0], item[1]))
    return [label for _, _, label in entries], [idx for _, idx, _ in entries]


_IGNORED_INPUT_PATTERNS = (
    "microsoft sound mapper",
    "primary sound capture",
    "stereo mix",
    "what u hear",
    "pc speaker",
    "loopback",
    "wave out",
)


def _is_supported_mic_name(name: str) -> bool:
    lower = (name or "").strip().lower()
    if not lower or lower.endswith("()"):
        return False
    return not any(pat in lower for pat in _IGNORED_INPUT_PATTERNS)


def filter_clean_input_devices(
    devices: List[dict],
    hostapis: Optional[List[dict]] = None,
    default_idx: Optional[int] = None,
) -> Tuple[List[str], List[Optional[int]]]:
    """Return only real, supported laptop microphones (WASAPI preferred, deduplicated)."""
    api_names = {i: (api.get("name") or "") for i, api in enumerate(hostapis or [])}
    candidates = []
    for idx, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) <= 0:
            continue
        name = (dev.get("name") or f"Microphone {idx}").strip()
        if not _is_supported_mic_name(name):
            continue
        api_name = api_names.get(dev.get("hostapi"), "")
        sr = float(dev.get("default_samplerate") or 0.0)
        candidates.append((idx, name, api_name, sr))

    if not candidates:
        return [], []

    wasapi = [c for c in candidates if "WASAPI" in c[2].upper()]
    mme = [c for c in candidates if "MME" in c[2].upper()]
    preferred = wasapi if wasapi else (mme if mme else candidates)

    seen_prefixes = set()
    names: List[str] = []
    indices: List[Optional[int]] = []
    for idx, name, api_name, sr in preferred:
        key = name.lower()[:24]
        if key in seen_prefixes:
            continue
        seen_prefixes.add(key)
        api_tag = _short_api_tag(api_name)
        rate_str = f"{sr / 1000.0:.1f}kHz".replace(".0kHz", "kHz") if sr > 0 else ""
        meta_parts = [p for p in (api_tag, rate_str) if p]
        meta = f" ({' | '.join(meta_parts)})" if meta_parts else ""
        default_tag = " [Default]" if idx == default_idx else ""
        names.append(f"[{idx}] {name}{meta}{default_tag}")
        indices.append(idx)

    return names, indices


def _is_device_stream_supported(device_idx: Optional[int], dev_info: dict) -> bool:
    """Verify PortAudio/WASAPI actually supports opening this input device."""
    native_rate = int(round(float(dev_info.get("default_samplerate") or 48000)))
    for rate in (16000, native_rate):
        try:
            sd.check_input_settings(device=device_idx, channels=1, samplerate=rate, dtype="float32")
            return True
        except Exception:
            continue
    return False


def query_input_devices() -> Tuple[List[str], List[Optional[int]]]:
    """Enumerate supported microphone input devices on the user's laptop via sounddevice."""
    try:
        devices = sd.query_devices()
        hostapis = sd.query_hostapis()
        default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
        names, indices = filter_clean_input_devices(devices, hostapis=hostapis, default_idx=default_in)
        verified_names: List[str] = []
        verified_indices: List[Optional[int]] = []
        for label, idx in zip(names, indices):
            if idx is not None and 0 <= idx < len(devices) and _is_device_stream_supported(idx, devices[idx]):
                verified_names.append(label)
                verified_indices.append(idx)
        return (verified_names, verified_indices) if verified_indices else (names, indices)
    except Exception:
        return [], []


LOCK_SCREEN_PIPE_PATH = r"\\.\pipe\VoiceAuthPipe"
PIPE_OFFLINE_HINT = "Offline - VoiceAuthService is stopped. Start VoiceAuthService and try again."


@dataclass
class LockScreenPipePingResult:
    """Result of one CMD:STATUS round-trip against the Lock Screen named pipe."""

    ok: bool
    response: str = ""
    latency_ms: Optional[float] = None
    detail: str = ""


def ping_lock_screen_pipe(pipe_path: str = LOCK_SCREEN_PIPE_PATH) -> LockScreenPipePingResult:
    """Ping VoiceAuthService over the named pipe with CMD:STATUS and measure round-trip latency."""
    try:
        t0 = time.perf_counter()
        with open(pipe_path, "r+b", buffering=0) as pipe:
            pipe.write(b"CMD:STATUS\n")
            resp = pipe.readline().decode("utf-8", errors="replace").strip()
        latency_ms = (time.perf_counter() - t0) * 1000.0
    except (FileNotFoundError, NotADirectoryError):
        return LockScreenPipePingResult(ok=False, detail=PIPE_OFFLINE_HINT)
    except PermissionError:
        return LockScreenPipePingResult(
            ok=False,
            detail="Offline - pipe access denied. Reinstall or restart VoiceAuthService and try again.",
        )
    except OSError:
        return LockScreenPipePingResult(ok=False, detail=PIPE_OFFLINE_HINT)
    except Exception as exc:  # keep the diagnostic button from crashing the UI thread
        return LockScreenPipePingResult(ok=False, detail=f"Pipe test failed: {exc}")

    if resp == "STATUS:READY":
        return LockScreenPipePingResult(
            ok=True,
            response=resp,
            latency_ms=latency_ms,
            detail=f"STATUS:READY ({latency_ms:.2f} ms)",
        )
    return LockScreenPipePingResult(
        ok=False,
        response=resp,
        latency_ms=latency_ms,
        detail=f"Unexpected response: {resp or 'empty'}",
    )


def format_lock_screen_pipe_result(result: LockScreenPipePingResult) -> str:
    """Format a pipe ping result for the Overview status label."""
    if result.ok:
        latency = result.latency_ms if result.latency_ms is not None else 0.0
        return f"Lock Screen Pipe: STATUS:READY ({latency:.2f} ms)"
    return f"Lock Screen Pipe: {result.detail or PIPE_OFFLINE_HINT}"


class OverviewView(ctk.CTkFrame):
    """Home dashboard displaying live Windows 11 Lock Screen readiness and quick actions."""

    def __init__(self, master, app_controller):
        super().__init__(master, fg_color="transparent")
        self.app = app_controller
        self._row_widgets: Dict[str, Tuple[ctk.CTkLabel, ctk.CTkLabel, ctk.CTkLabel]] = {}
        self._pending_update = None
        self._last_pipe_ping_result: Optional[LockScreenPipePingResult] = None
        self._build_ui()
        self.refresh_diagnostics()
        self.check_updates_async(silent=True)

    def _build_ui(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            title_col,
            text="Windows 11 Voice Unlock Overview",
            font=font(22, "bold"),
            text_color=PALETTE["text_primary"],
            anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_col,
            text="Check system readiness before locking your PC with Win + L.",
            font=font(13),
            text_color=PALETTE["text_secondary"],
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        self.refresh_btn = ctk.CTkButton(
            header,
            text="Refresh Checks",
            width=130,
            height=34,
            fg_color=PALETTE["bg_card_alt"],
            hover_color=PALETTE["border"],
            font=font(12, "bold"),
            command=self.refresh_diagnostics,
        )
        self.refresh_btn.pack(side="right", pady=4)

        self.update_btn = ctk.CTkButton(
            header,
            text="Check Updates",
            width=130,
            height=34,
            fg_color=PALETTE["bg_card_alt"],
            hover_color=PALETTE["border"],
            font=font(12, "bold"),
            command=self._on_update_clicked,
        )
        self.update_btn.pack(side="right", padx=(0, 8), pady=4)

        self.banner = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_card"],
            corner_radius=10,
            border_width=1,
            border_color=PALETTE["border"],
        )
        self.banner.pack(fill="x", pady=(0, 14))

        self.banner_title = ctk.CTkLabel(
            self.banner,
            text="Checking system readiness...",
            font=font(15, "bold"),
            text_color=PALETTE["text_primary"],
            anchor="w",
        )
        self.banner_title.pack(anchor="w", padx=18, pady=(14, 2))
        self.banner_sub = ctk.CTkLabel(
            self.banner,
            text="Probing offline models, voiceprint, DPAPI vault, background service, and Lock Screen tile.",
            font=font(12),
            text_color=PALETTE["text_secondary"],
            anchor="w",
        )
        self.banner_sub.pack(anchor="w", padx=18, pady=(0, 14))

        self.checks_card = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_card"],
            corner_radius=10,
            border_width=1,
            border_color=PALETTE["border"],
        )
        self.checks_card.pack(fill="both", expand=True, pady=(0, 14))

        check_defs = [
            ("models", "Offline AI Models"),
            ("voiceprint", "Voiceprint Profile"),
            ("vault", "DPAPI Password Vault"),
            ("service", "Background Service"),
            ("pipe", "Named Pipe IPC"),
            ("provider", "Lock Screen Provider"),
        ]
        for idx, (key, label) in enumerate(check_defs):
            row = ctk.CTkFrame(self.checks_card, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=(12 if idx == 0 else 6, 12 if idx == len(check_defs) - 1 else 6))

            name_lbl = ctk.CTkLabel(row, text=label, width=165, anchor="w", font=font(13, "bold"), text_color=PALETTE["text_primary"])
            name_lbl.pack(side="left")

            badge_lbl = ctk.CTkLabel(
                row,
                text="CHECKING",
                width=90,
                corner_radius=6,
                fg_color=PALETTE["bg_card_alt"],
                text_color=PALETTE["text_secondary"],
                font=font(11, "bold"),
            )
            badge_lbl.pack(side="left", padx=(6, 12))

            detail_lbl = ctk.CTkLabel(row, text="...", anchor="w", font=font(12), text_color=PALETTE["text_secondary"])
            detail_lbl.pack(side="left", fill="x", expand=True)
            self._row_widgets[key] = (name_lbl, badge_lbl, detail_lbl)

        self.mic_summary_label = ctk.CTkLabel(
            self.checks_card,
            text="Active Microphone: Detecting...",
            anchor="w",
            font=font(12),
            text_color=PALETTE["text_secondary"],
        )
        self.mic_summary_label.pack(fill="x", padx=16, pady=(2, 6))

        pipe_row = ctk.CTkFrame(self.checks_card, fg_color="transparent")
        pipe_row.pack(fill="x", padx=16, pady=(0, 12))

        self.pipe_test_btn = ctk.CTkButton(
            pipe_row,
            text="Test Lock Screen Pipe (STATUS)",
            width=230,
            height=34,
            fg_color=PALETTE["bg_card_alt"],
            hover_color=PALETTE["border"],
            font=font(12, "bold"),
            command=self.test_lock_screen_pipe,
        )
        self.pipe_test_btn.pack(side="left")

        self.pipe_status_label = ctk.CTkLabel(
            pipe_row,
            text="Lock Screen Pipe: not tested yet.",
            anchor="w",
            font=font(12),
            text_color=PALETTE["text_secondary"],
        )
        self.pipe_status_label.pack(side="left", fill="x", expand=True, padx=(12, 0))

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x")
        ctk.CTkButton(
            actions,
            text="1. Run One-Click Setup",
            height=38,
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            font=font(13, "bold"),
            command=lambda: self.app.show_view("setup"),
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            actions,
            text="2. Enroll Voice",
            height=38,
            fg_color=PALETTE["bg_card_alt"],
            hover_color=PALETTE["border"],
            font=font(13, "bold"),
            command=lambda: self.app.show_view("enroll"),
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            actions,
            text="3. Save Windows Password",
            height=38,
            fg_color=PALETTE["bg_card_alt"],
            hover_color=PALETTE["border"],
            font=font(13, "bold"),
            command=lambda: self.app.show_view("security"),
        ).pack(side="left")

    def refresh_diagnostics(self):
        self.refresh_btn.configure(state="disabled", text="Checking...")

        def _worker():
            report = run_preflight_diagnostics(base_dir=BASE_DIR)
            try:
                if self.winfo_exists():
                    self.after(0, lambda: self._apply_report(report))
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def test_lock_screen_pipe(self):
        """Ping VoiceAuthService with CMD:STATUS in the background and show live round-trip latency."""
        self.pipe_test_btn.configure(state="disabled", text="Testing...")
        self.pipe_status_label.configure(
            text="Pinging VoiceAuthPipe (CMD:STATUS)...",
            text_color=PALETTE["text_secondary"],
        )

        def _worker():
            result = ping_lock_screen_pipe()
            try:
                if self.winfo_exists():
                    self.after(0, lambda: self._apply_pipe_ping_result(result))
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_pipe_ping_result(self, result: LockScreenPipePingResult):
        self._last_pipe_ping_result = result
        self.pipe_test_btn.configure(state="normal", text="Test Lock Screen Pipe (STATUS)")
        self.pipe_status_label.configure(
            text=format_lock_screen_pipe_result(result),
            text_color=PALETTE["success"] if result.ok else PALETTE["warning"],
        )

    def check_updates_async(self, silent: bool = False):
        """Check GitHub Releases in background for any version newer than local VERSION."""
        if not silent:
            self.update_btn.configure(state="disabled", text="Checking...")

        def _worker():
            from enrollment_app.app_updater import check_for_app_update
            res = check_for_app_update()

            def _ui():
                self.update_btn.configure(state="normal")
                if res.ok and res.update_available:
                    self._pending_update = res
                    btn_txt = f"Update v{res.latest_version}*" if res.same_version_update else f"Install v{res.latest_version}"
                    banner_txt = (
                        f"Updated build available for v{res.latest_version}. Click Update to install in-place."
                        if res.same_version_update
                        else f"Update available: v{res.latest_version} (installed v{res.current_version}). Click Install to update."
                    )
                    self.update_btn.configure(
                        text=btn_txt,
                        fg_color=PALETTE["accent"],
                        hover_color=PALETTE["accent_hover"],
                    )
                    self.banner_sub.configure(
                        text=banner_txt,
                        text_color=PALETTE["accent"],
                    )
                elif not silent:
                    msg = f"Up to date (v{res.current_version})" if res.ok else "Update check offline"
                    self.update_btn.configure(text=msg, fg_color=PALETTE["bg_card_alt"])
                    if res.error:
                        self.banner_sub.configure(text=res.error, text_color=PALETTE["warning"])
                else:
                    self.update_btn.configure(text="Check Updates", fg_color=PALETTE["bg_card_alt"])

            try:
                if self.winfo_exists():
                    self.after(0, _ui)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_clicked(self):
        if self._pending_update and self._pending_update.update_available:
            res = self._pending_update
            self.update_btn.configure(state="disabled", text="Downloading...")

            def _worker():
                from enrollment_app.app_updater import download_and_launch_update
                ok, msg = download_and_launch_update(res, target_dir=BASE_DIR)

                def _ui():
                    self.update_btn.configure(
                        state="normal",
                        text=f"Install v{res.latest_version}" if not ok else "Updating...",
                    )
                    self.banner_sub.configure(
                        text=msg,
                        text_color=PALETTE["success"] if ok else PALETTE["warning"],
                    )

                try:
                    if self.winfo_exists():
                        self.after(0, _ui)
                except RuntimeError:
                    pass

            threading.Thread(target=_worker, daemon=True).start()
        else:
            self.check_updates_async(silent=False)

    def _update_mic_banner(self):
        from enrollment_app.mic_config import load_mic_profile
        saved = load_mic_profile()
        if saved and saved.device_label:
            tag = "Verified" if saved.tested_ok else "Saved"
            self.mic_summary_label.configure(
                text=f"Active Microphone ({tag}): {saved.device_label} ({saved.sample_rate} Hz)",
                text_color=PALETTE["success"] if saved.tested_ok else PALETTE["text_secondary"],
            )
        elif self.app.device_names:
            self.mic_summary_label.configure(text=f"Active Microphone (Default): {self.app.device_names[0]}")

    def _apply_report(self, report: DiagnosticsReport):
        self.refresh_btn.configure(state="normal", text="Refresh Checks")
        self._update_mic_banner()
        if report.ready_for_lockscreen:
            self.banner.configure(border_color=PALETTE["success"])
            self.banner_title.configure(text="Ready for Windows 11 Lock Screen (Win + L)", text_color=PALETTE["success"])
            self.banner_sub.configure(text="All biometric models, service IPC, DPAPI vault, and LogonUI tile checks passed.")
            self.app.set_global_status("Lock Screen Ready", True)
        else:
            self.banner.configure(border_color=PALETTE["warning"])
            self.banner_title.configure(text="Setup Steps Remaining", text_color=PALETTE["warning"])
            self.banner_sub.configure(text="Complete any items marked ACTION below using the sidebar steps.")
            self.app.set_global_status("Setup Incomplete", False)

        for item in report.items:
            widgets = self._row_widgets.get(item.key)
            if not widgets:
                continue
            _, badge_lbl, detail_lbl = widgets
            if item.ok:
                badge_lbl.configure(text="READY", fg_color=PALETTE["success_soft"], text_color=PALETTE["success"])
            else:
                badge_lbl.configure(text="ACTION", fg_color=PALETTE["warning_soft"], text_color=PALETTE["warning"])
            detail_lbl.configure(text=item.detail)


class PlaceholderView(ctk.CTkFrame):
    """Graceful view container when optional phase modules are not yet loaded."""

    def __init__(self, master, title: str, subtitle: str):
        super().__init__(master, fg_color="transparent")
        card = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_card"],
            corner_radius=10,
            border_width=1,
            border_color=PALETTE["border"],
        )
        card.pack(fill="both", expand=True, padx=4, pady=4)
        ctk.CTkLabel(card, text=title, font=font(20, "bold"), text_color=PALETTE["text_primary"]).pack(pady=(60, 8))
        ctk.CTkLabel(card, text=subtitle, font=font(13), text_color=PALETTE["text_secondary"], wraplength=480).pack(pady=(0, 20))


def is_user_admin() -> bool:
    """Return True when the current Windows process holds Administrator privileges."""
    if os.name != "nt":
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def ensure_admin_elevation(argv: Optional[List[str]] = None) -> bool:
    """Relaunch VoiceAuth elevated via Windows UAC when launched without Administrator privileges.

    Returns True if an elevated relaunch was triggered (caller should exit), or False if
    already elevated, running in non-Windows / headless test mode, or elevation was skipped.
    """
    if os.name != "nt" or os.environ.get("VOICEAUTH_NO_ELEVATE") == "1":
        return False
    args_list = list(sys.argv[1:] if argv is None else argv)
    if "--no-elevate" in args_list or is_user_admin():
        return False

    if getattr(sys, "frozen", False):
        exe_path = sys.executable
        cli_args = args_list
    else:
        pyw_candidate = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe_path = pyw_candidate if os.path.isfile(pyw_candidate) else sys.executable
        cli_args = ["-m", "enrollment_app.app", *args_list]

    param_str = subprocess.list2cmdline(cli_args) if cli_args else ""
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe_path, param_str, BASE_DIR, 1)
        return int(rc) > 32
    except Exception:
        return False


def _cleanup_legacy_startup_uac():
    """Remove legacy Startup folder .lnk if present and ensure UAC-free elevated VoiceAuthTray logon task."""
    if os.name != "nt" or os.environ.get("VOICEAUTH_NO_ELEVATE") == "1":
        return
    try:
        startup_dir = os.path.join(
            os.environ.get("APPDATA", ""),
            "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
        )
        legacy_lnk = os.path.join(startup_dir, "VoiceAuth.lnk")
        if os.path.isfile(legacy_lnk):
            os.remove(legacy_lnk)
    except Exception:
        pass
    if is_user_admin():
        try:
            pyw_candidate = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            exe_path = sys.executable if getattr(sys, "frozen", False) else (
                pyw_candidate if os.path.isfile(pyw_candidate) else sys.executable
            )
            app_script = os.path.join(BASE_DIR, "enrollment_app", "app.py")
            tray_cmd = f'"{exe_path}" --tray' if getattr(sys, "frozen", False) else f'"{exe_path}" "{app_script}" --tray'
            subprocess.run(
                ["schtasks.exe", "/Create", "/TN", "VoiceAuthTray", "/TR", tray_cmd, "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"],
                capture_output=True,
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=10,
            )
        except Exception:
            pass


def _signal_existing_tray_instance() -> Optional[Tuple[int, int]]:
    """Acquire a single-instance mutex or signal the active VoiceAuth tray window to open."""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        mutex = kernel32.CreateMutexW(None, False, "Local\\VoiceAuthTraySingleInstance")
        already_exists = kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
        event = kernel32.CreateEventW(None, False, False, "Local\\VoiceAuthTrayShowEvent")
        if already_exists:
            if event:
                kernel32.SetEvent(event)
                kernel32.CloseHandle(event)
            if mutex:
                kernel32.CloseHandle(mutex)
            return None
        return (mutex, event)
    except Exception:
        return None


def compute_responsive_geometry(work_w: int, work_h: int, left: int = 0, top: int = 0) -> Tuple[int, int, int, int, int, int]:
    """Compute responsive physical-pixel (width, height, x, y, min_w, min_h) for any screen from 720p to 4K."""
    usable_w = max(640, int(work_w))
    usable_h = max(480, int(work_h))
    max_w = max(1180, int(usable_w * 0.60)) if usable_w > 1920 else 1180
    max_h = max(840, int(usable_h * 0.72)) if usable_h > 1080 else 840
    target_w = min(max(760, int(usable_w * 0.72)), max_w, max(640, usable_w - 24))
    target_h = min(max(540, int(usable_h * 0.80)), max_h, max(480, usable_h - 24))
    min_w = min(720, target_w)
    min_h = min(460, target_h)
    x = int(left) + max(8, usable_w - target_w - 14)
    y = int(top) + max(8, usable_h - target_h - 14)
    return target_w, target_h, x, y, min_w, min_h


class EnrollmentApp(ctk.CTk):
    """Unified Windows 11 Fluent Tray Application for Voice Authentication."""

    def __init__(self, start_minimized: bool = True, enable_tray: bool = True, single_instance_handles=None):
        super().__init__()
        self.title("Voice Authentication for Windows 11")
        self._configure_dpi_scaling()
        left, top, work_w, work_h = self._get_active_work_area()
        win_w, win_h, win_x, win_y, min_w, min_h = compute_responsive_geometry(work_w, work_h, left, top)
        self._restore_bounds = (win_w, win_h, win_x, win_y)
        self._min_bounds = (min_w, min_h)
        self._set_physical_minsize(min_w, min_h)
        self._set_physical_geometry(win_w, win_h, win_x, win_y)
        self.configure(fg_color=PALETTE["bg_window"])
        if os.name == "nt":
            try:
                # Borderless Fluent popup (no taskbar button, no legacy red square toolwindow X)
                self.overrideredirect(True)
                self._apply_win11_rounded_corners()
            except Exception:
                pass

        from enrollment_app.mic_config import resolve_preferred_device_index
        self.device_names, self.device_indices = self.get_input_devices()
        self.selected_device_index: Optional[int] = resolve_preferred_device_index(self.device_names, self.device_indices)

        self._nav_buttons: Dict[str, ctk.CTkButton] = {}
        self._views: Dict[str, ctk.CTkFrame] = {}
        self._active_key: Optional[str] = None
        self._tray_notified = False
        self._exiting = False
        self._is_maximized = False
        self._restore_geometry = f"{win_w}x{win_h}+{win_x}+{win_y}"
        self._single_instance_handles = single_instance_handles
        self.tray_controller = None

        self._build_shell()
        self._install_resize_grips()
        self.show_view("overview")
        self._init_tray(enable_tray=enable_tray)
        self._start_instance_listener()

        if start_minimized and self.tray_controller is not None:
            self.withdraw()
            if self.tray_controller.icon_registered:
                self._tray_notified = True
                self.tray_controller.show_notification(
                    "VoiceAuth Active in Tray (Administrator)" if is_user_admin() else "VoiceAuth Active in Tray",
                    "Running near the Wi-Fi / Clock tray area. Click the VoiceAuth icon to open.",
                )
        else:
            self._position_near_tray()

    def _start_instance_listener(self):
        if os.name != "nt" or not self._single_instance_handles:
            return
        _mutex, event_handle = self._single_instance_handles
        if not event_handle:
            return

        def _wait_loop():
            kernel32 = ctypes.windll.kernel32
            while not self._exiting:
                res = kernel32.WaitForSingleObject(event_handle, 500)
                if res == 0 and not self._exiting:
                    self._marshal_to_ui(self.restore_from_tray)

        threading.Thread(target=_wait_loop, daemon=True).start()

    def _configure_dpi_scaling(self):
        """Normalize CustomTkinter scaling across 100%-250% DPI laptops so geometry never double-scales."""
        if os.name != "nt":
            return
        try:
            dpi = 96
            if hasattr(ctypes.windll.user32, "GetDpiForSystem"):
                dpi = int(ctypes.windll.user32.GetDpiForSystem()) or 96
            scale = dpi / 96.0
            ctk.set_window_scaling(1.0)
            if scale > 1.35:
                ctk.set_widget_scaling(1.35 / scale)
            else:
                ctk.set_widget_scaling(1.0)
        except Exception:
            pass

    def _window_scale_factor(self) -> float:
        """Return CustomTkinter's active window scaling factor."""
        try:
            scale = float(self._get_window_scaling())
            return scale if scale > 0.1 else 1.0
        except Exception:
            return 1.0

    def _set_physical_geometry(self, phys_w: int, phys_h: int, phys_x: int, phys_y: int):
        """Apply physical-pixel bounds cleanly without CustomTkinter double-scaling."""
        scale = self._window_scale_factor()
        log_w = max(1, int(round(phys_w / scale)))
        log_h = max(1, int(round(phys_h / scale)))
        self.geometry(f"{log_w}x{log_h}+{int(phys_x)}+{int(phys_y)}")

    def _set_physical_minsize(self, min_w: int, min_h: int):
        """Apply physical-pixel minimum window dimensions."""
        scale = self._window_scale_factor()
        self.minsize(max(320, int(round(min_w / scale))), max(240, int(round(min_h / scale))))

    def _get_active_work_area(self) -> Tuple[int, int, int, int]:
        """Return (left, top, width, height) of the active monitor work area (720p to 4K)."""
        if os.name == "nt":
            try:
                class _RECT(ctypes.Structure):
                    _fields_ = [
                        ("left", ctypes.c_long),
                        ("top", ctypes.c_long),
                        ("right", ctypes.c_long),
                        ("bottom", ctypes.c_long),
                    ]

                class _MONITORINFO(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", ctypes.c_uint),
                        ("rcMonitor", _RECT),
                        ("rcWork", _RECT),
                        ("dwFlags", ctypes.c_uint),
                    ]

                hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                hmon = ctypes.windll.user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)
                if hmon:
                    mi = _MONITORINFO()
                    mi.cbSize = ctypes.sizeof(_MONITORINFO)
                    if ctypes.windll.user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
                        w = max(640, int(mi.rcWork.right - mi.rcWork.left))
                        h = max(480, int(mi.rcWork.bottom - mi.rcWork.top))
                        return int(mi.rcWork.left), int(mi.rcWork.top), w, h

                rect = _RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                    w = max(640, int(rect.right - rect.left))
                    h = max(480, int(rect.bottom - rect.top))
                    return int(rect.left), int(rect.top), w, h
            except Exception:
                pass
        sw = max(640, int(self.winfo_screenwidth()))
        sh = max(480, int(self.winfo_screenheight()) - 48)
        return 0, 0, sw, sh

    def _position_near_tray(self):
        """Anchor window cleanly at bottom-right above the taskbar, clamped to any screen resolution."""
        try:
            self.update_idletasks()
            left, top, work_w, work_h = self._get_active_work_area()
            win_w, win_h, x, y, min_w, min_h = compute_responsive_geometry(work_w, work_h, left, top)
            self._min_bounds = (min_w, min_h)
            self._set_physical_minsize(min_w, min_h)
            if not self._is_maximized:
                self._restore_bounds = (win_w, win_h, x, y)
                self._restore_geometry = f"{win_w}x{win_h}+{x}+{y}"
                self._set_physical_geometry(win_w, win_h, x, y)
        except Exception:
            pass

    def _marshal_to_ui(self, fn):
        if self._exiting:
            return
        try:
            self.after(0, fn)
        except Exception:
            pass

    def _init_tray(self, enable_tray: bool = True):
        if not enable_tray:
            self.protocol("WM_DELETE_WINDOW", self.quit_application)
            return
        try:
            from enrollment_app.tray_icon import VoiceAuthTrayIcon

            tray = VoiceAuthTrayIcon(
                tooltip="VoiceAuth (Administrator)" if is_user_admin() else "VoiceAuth for Windows 11",
                on_open=lambda: self._marshal_to_ui(self.restore_from_tray),
                on_toggle=lambda: self._marshal_to_ui(self.toggle_tray_window),
                on_enroll=lambda: self._marshal_to_ui(lambda: self._open_tray_tab("enroll")),
                on_settings=lambda: self._marshal_to_ui(lambda: self._open_tray_tab("settings")),
                on_hide=lambda: self._marshal_to_ui(self.hide_to_tray),
                on_exit=lambda: self._marshal_to_ui(self.quit_application),
            )
            if tray.start():
                self.tray_controller = tray
                if tray.icon_registered:
                    self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
                else:
                    self.protocol("WM_DELETE_WINDOW", self.quit_application)
                return
        except Exception:
            pass
        self.protocol("WM_DELETE_WINDOW", self.quit_application)

    def toggle_tray_window(self):
        """Toggle visibility cleanly when clicking the tray icon (G-Helper style)."""
        if self._exiting:
            return
        try:
            if self.state() == "withdrawn":
                self.restore_from_tray()
            else:
                self.hide_to_tray()
        except Exception:
            self.restore_from_tray()

    def _open_tray_tab(self, tab_key: str):
        self.restore_from_tray()
        if tab_key in dict(NAV_ITEMS):
            self.show_view(tab_key)

    def hide_to_tray(self):
        """Minimize the desktop window into the Windows System Tray."""
        if self.tray_controller is None:
            self.quit_application()
            return
        self.withdraw()
        if not self._tray_notified:
            self._tray_notified = True
            self.tray_controller.show_notification(
                "VoiceAuth in System Tray",
                "VoiceAuth stays active in the tray. Click its icon to open or right-click to exit.",
            )

    def restore_from_tray(self):
        """Restore the tray popup window anchored cleanly near the Windows System Tray."""
        if self._exiting:
            return
        try:
            self._position_near_tray()
            self.deiconify()
            self.lift()
            self.focus_force()
            self.attributes("-topmost", True)
            self.after(120, lambda: self.attributes("-topmost", False))
        except Exception:
            pass

    def quit_application(self):
        """Shut down the tray icon and close the application completely."""
        self._exiting = True
        if self.tray_controller is not None:
            try:
                self.tray_controller.stop()
            except Exception:
                pass
            self.tray_controller = None
        if os.name == "nt" and self._single_instance_handles:
            for handle in self._single_instance_handles:
                if handle:
                    try:
                        ctypes.windll.kernel32.CloseHandle(handle)
                    except Exception:
                        pass
            self._single_instance_handles = None
        super().destroy()

    def destroy(self):
        """Ensure tray resources are released whenever the window is destroyed."""
        self.quit_application()

    def get_input_devices(self) -> Tuple[List[str], List[Optional[int]]]:
        return query_input_devices()

    def _apply_win11_rounded_corners(self):
        """Enable native Windows 11 DWM rounded corners on borderless tray popup."""
        if os.name != "nt":
            return
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
            dwm_round = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), 33, ctypes.byref(dwm_round), ctypes.sizeof(dwm_round)
            )
            border_color = ctypes.c_uint32(0x003D322B)  # Subtle dark slate border (COLORREF 0x00BBGGRR)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), 34, ctypes.byref(border_color), ctypes.sizeof(border_color)
            )
        except Exception:
            pass

    def _start_drag(self, event):
        self._drag_origin_x = event.x_root - self.winfo_x()
        self._drag_origin_y = event.y_root - self.winfo_y()

    def _on_drag(self, event):
        if getattr(self, "_is_maximized", False):
            return
        try:
            x = event.x_root - getattr(self, "_drag_origin_x", 0)
            y = event.y_root - getattr(self, "_drag_origin_y", 0)
            self.geometry(f"+{x}+{y}")
        except Exception:
            pass

    def toggle_maximize_restore(self):
        """Toggle between responsive tray popup size and full active-monitor work area."""
        left, top, work_w, work_h = self._get_active_work_area()
        if not getattr(self, "_is_maximized", False):
            try:
                cur_w = int(self.winfo_width())
                cur_h = int(self.winfo_height())
                cur_x = int(self.winfo_x())
                cur_y = int(self.winfo_y())
                if cur_w > 50 and cur_h > 50:
                    self._restore_bounds = (cur_w, cur_h, cur_x, cur_y)
                    self._restore_geometry = f"{cur_w}x{cur_h}+{cur_x}+{cur_y}"
            except Exception:
                pass
            self._set_physical_geometry(work_w, work_h, left, top)
            self._is_maximized = True
            if hasattr(self, "max_restore_btn"):
                self.max_restore_btn.configure(text="❐")
        else:
            win_w, win_h, x, y, _, _ = compute_responsive_geometry(work_w, work_h, left, top)
            bw, bh, bx, by = getattr(self, "_restore_bounds", (win_w, win_h, x, y))
            if bw <= 50 or bh <= 50:
                bw, bh, bx, by = win_w, win_h, x, y
            self._set_physical_geometry(bw, bh, bx, by)
            self._is_maximized = False
            if hasattr(self, "max_restore_btn"):
                self.max_restore_btn.configure(text="□")

    def _install_resize_grips(self):
        """Add 8-way corner and edge resize grips with expanding/minimizing arrow cursors."""
        import tkinter as tk

        grips = [
            ("n", "size_ns", {"relx": 0.0, "rely": 0.0, "relwidth": 1.0, "height": 5, "x": 10}),
            ("s", "size_ns", {"relx": 0.0, "rely": 1.0, "relwidth": 1.0, "height": 5, "anchor": "sw"}),
            ("w", "size_we", {"relx": 0.0, "rely": 0.0, "width": 5, "relheight": 1.0}),
            ("e", "size_we", {"relx": 1.0, "rely": 0.0, "width": 5, "relheight": 1.0, "anchor": "ne"}),
            ("nw", "size_nw_se", {"relx": 0.0, "rely": 0.0, "width": 12, "height": 12}),
            ("ne", "size_ne_sw", {"relx": 1.0, "rely": 0.0, "width": 6, "height": 6, "anchor": "ne"}),
            ("sw", "size_ne_sw", {"relx": 0.0, "rely": 1.0, "width": 12, "height": 12, "anchor": "sw"}),
            ("se", "size_nw_se", {"relx": 1.0, "rely": 1.0, "width": 14, "height": 14, "anchor": "se"}),
        ]
        self._resize_grips = []
        bg = PALETTE["bg_window"]
        for edge, cursor, place_kw in grips:
            grip = tk.Frame(self, bg=bg, cursor=cursor, bd=0, highlightthickness=0)
            grip.place(**place_kw)
            grip.lift()
            grip.bind("<ButtonPress-1>", lambda ev, e=edge: self._start_resize(e, ev))
            grip.bind("<B1-Motion>", lambda ev, e=edge: self._on_resize(e, ev))
            self._resize_grips.append((edge, grip))

    def _start_resize(self, edge: str, event):
        self._resize_state = {
            "edge": edge,
            "rx": event.x_root,
            "ry": event.y_root,
            "x": int(self.winfo_x()),
            "y": int(self.winfo_y()),
            "w": max(1, int(self.winfo_width())),
            "h": max(1, int(self.winfo_height())),
        }

    def _on_resize(self, edge: str, event):
        st = getattr(self, "_resize_state", None)
        if not st:
            return
        dx = event.x_root - st["rx"]
        dy = event.y_root - st["ry"]
        min_w, min_h = getattr(self, "_min_bounds", (640, 460))
        _, _, work_w, work_h = self._get_active_work_area()

        x, y, w, h = st["x"], st["y"], st["w"], st["h"]
        if "e" in edge:
            w = max(min_w, min(work_w, st["w"] + dx))
        if "s" in edge:
            h = max(min_h, min(work_h, st["h"] + dy))
        if "w" in edge:
            new_w = max(min_w, min(work_w, st["w"] - dx))
            x = st["x"] + (st["w"] - new_w)
            w = new_w
        if "n" in edge:
            new_h = max(min_h, min(work_h, st["h"] - dy))
            y = st["y"] + (st["h"] - new_h)
            h = new_h

        self._is_maximized = False
        if hasattr(self, "max_restore_btn"):
            self.max_restore_btn.configure(text="□")
        self._restore_bounds = (w, h, x, y)
        self._restore_geometry = f"{w}x{h}+{x}+{y}"
        self._set_physical_geometry(w, h, x, y)

    def _build_shell(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)

        # Custom Windows 11 Fluent Title Bar (draggable + sleek close/hide controls)
        self.titlebar = ctk.CTkFrame(self, height=36, corner_radius=0, fg_color=PALETTE["bg_sidebar"])
        self.titlebar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.titlebar.grid_propagate(False)

        title_text = "VoiceAuth  •  Administrator" if is_user_admin() else "VoiceAuth for Windows 11"
        self.titlebar_label = ctk.CTkLabel(
            self.titlebar,
            text=title_text,
            font=font(11, "bold"),
            text_color=PALETTE["text_muted"],
            anchor="w",
        )
        self.titlebar_label.pack(side="left", padx=14)

        self.close_btn = ctk.CTkButton(
            self.titlebar,
            text="✕",
            width=34,
            height=26,
            corner_radius=7,
            fg_color="transparent",
            hover_color="#c42b1c",
            text_color=PALETTE["text_secondary"],
            font=font(12, "bold"),
            command=self.hide_to_tray,
        )
        self.close_btn.pack(side="right", padx=(2, 8), pady=5)

        self.max_restore_btn = ctk.CTkButton(
            self.titlebar,
            text="□",
            width=34,
            height=26,
            corner_radius=7,
            fg_color="transparent",
            hover_color=PALETTE["bg_card_alt"],
            text_color=PALETTE["text_secondary"],
            font=font(11, "bold"),
            command=self.toggle_maximize_restore,
        )
        self.max_restore_btn.pack(side="right", padx=2, pady=5)

        self.min_btn = ctk.CTkButton(
            self.titlebar,
            text="—",
            width=34,
            height=26,
            corner_radius=7,
            fg_color="transparent",
            hover_color=PALETTE["bg_card_alt"],
            text_color=PALETTE["text_secondary"],
            font=font(11, "bold"),
            command=self.hide_to_tray,
        )
        self.min_btn.pack(side="right", padx=2, pady=5)

        for drag_w in (self.titlebar, self.titlebar_label):
            drag_w.bind("<ButtonPress-1>", self._start_drag)
            drag_w.bind("<B1-Motion>", self._on_drag)
            drag_w.bind("<Double-Button-1>", lambda _e: self.toggle_maximize_restore())

        # Left Navigation Sidebar
        self.sidebar = ctk.CTkFrame(self, width=220, corner_radius=0, fg_color=PALETTE["bg_sidebar"])
        self.sidebar.grid(row=1, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        brand = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand.pack(fill="x", padx=18, pady=(22, 18))
        ctk.CTkLabel(brand, text="VoiceAuth", font=font(20, "bold"), text_color=PALETTE["text_primary"], anchor="w").pack(anchor="w")
        ctk.CTkLabel(brand, text="Windows 11 Biometric Login", font=font(11), text_color=PALETTE["text_muted"], anchor="w").pack(anchor="w")

        self.status_pill = ctk.CTkLabel(
            self.sidebar,
            text="Checking...",
            corner_radius=8,
            height=28,
            fg_color=PALETTE["bg_card_alt"],
            text_color=PALETTE["text_secondary"],
            font=font(11, "bold"),
        )
        self.status_pill.pack(fill="x", padx=16, pady=(0, 18))

        for key, label in NAV_ITEMS:
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                height=38,
                anchor="w",
                corner_radius=8,
                fg_color="transparent",
                hover_color=PALETTE["bg_card_alt"],
                text_color=PALETTE["text_secondary"],
                font=font(13, "bold"),
                command=lambda k=key: self.show_view(k),
            )
            btn.pack(fill="x", padx=12, pady=3)
            self._nav_buttons[key] = btn

        from enrollment_app.app_updater import get_current_version
        footer = ctk.CTkLabel(
            self.sidebar,
            text=f"v{get_current_version()}  |  100% Offline  |  DPAPI",
            font=font(11),
            text_color=PALETTE["text_muted"],
        )
        footer.pack(side="bottom", pady=16)

        # Main Scrollable Content Area (ensures all buttons remain reachable from 720p to 4K)
        self.content = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.content.grid(row=1, column=1, sticky="nsew", padx=20, pady=(10, 18))

    def set_global_status(self, text: str, ready: bool):
        if ready:
            self.status_pill.configure(text=text, fg_color=PALETTE["success_soft"], text_color=PALETTE["success"])
        else:
            self.status_pill.configure(text=text, fg_color=PALETTE["warning_soft"], text_color=PALETTE["warning"])

    def _create_view(self, key: str) -> ctk.CTkFrame:
        if key == "overview":
            return OverviewView(self.content, self)

        if key == "setup":
            try:
                from enrollment_app.setup_wizard import SetupWizardView
                return SetupWizardView(
                    self.content,
                    on_complete=self.refresh_overview,
                    on_next=lambda: self.show_view("enroll"),
                )
            except ImportError:
                return PlaceholderView(self.content, "One-Click Setup", "Setup orchestrator module loads here.")

        if key == "enroll":
            try:
                import json
                from enrollment_app.enrollment_wizard import EnrollmentWizardView

                default_phrase = "hello welcome back"
                vp_path = os.path.join(BASE_DIR, "user_voiceprint.dat")
                if os.path.exists(vp_path):
                    try:
                        with open(vp_path, "r", encoding="utf-8") as f:
                            default_phrase = json.load(f).get("passphrase", default_phrase) or default_phrase
                    except Exception:
                        pass

                return EnrollmentWizardView(
                    self.content,
                    username=os.environ.get("USERNAME", "User"),
                    passphrase=default_phrase,
                    device_index=self.selected_device_index,
                    device_names=self.device_names,
                    device_indices=self.device_indices,
                    on_device_changed=self._handle_device_changed,
                    on_back_callback=lambda: self.show_view("overview"),
                    on_complete_callback=lambda _path: self.refresh_overview(),
                    on_next_callback=lambda: self.show_view("security"),
                )
            except Exception as exc:
                return PlaceholderView(self.content, "Voice Enrollment", f"Unable to load Enrollment view: {exc}")

        if key == "security":
            try:
                from enrollment_app.security_view import SecurityVaultView
                return SecurityVaultView(
                    self.content,
                    on_saved=self.refresh_overview,
                    on_next=lambda: self.show_view("overview"),
                )
            except ImportError:
                return PlaceholderView(self.content, "DPAPI Password Vault", "Password vault view loads here.")

        if key == "settings":
            try:
                from enrollment_app.settings_view import SettingsRepairView
                return SettingsRepairView(self.content, on_changed=self.refresh_overview)
            except ImportError:
                return PlaceholderView(self.content, "Repair & Settings", "Service repair and settings controls load here.")

        return PlaceholderView(self.content, "VoiceAuth", "Unknown view.")

    def refresh_overview(self):
        overview = self._views.get("overview")
        if isinstance(overview, OverviewView):
            overview.refresh_diagnostics()

    def _handle_device_changed(self, idx: Optional[int]):
        from enrollment_app.mic_config import MicProfile, save_mic_profile
        self.selected_device_index = idx
        label = ""
        if idx in self.device_indices:
            label = self.device_names[self.device_indices.index(idx)]
        save_mic_profile(MicProfile(device_index=idx, device_label=label, tested_ok=True))
        self.refresh_overview()

    def show_view(self, key: str):
        if self._active_key and self._active_key in self._views:
            self._views[self._active_key].pack_forget()

        if key not in self._views:
            self._views[key] = self._create_view(key)

        self._views[key].pack(fill="both", expand=True)
        self._active_key = key

        for k, btn in self._nav_buttons.items():
            if k == key:
                btn.configure(fg_color=PALETTE["accent_soft"], text_color=PALETTE["text_primary"])
            else:
                btn.configure(fg_color="transparent", text_color=PALETTE["text_secondary"])

        if key == "overview":
            self.refresh_overview()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Voice Authentication System Tray App")
    parser.add_argument("--tab", default="overview", help="Initial navigation tab")
    parser.add_argument("--show", action="store_true", help="Open window immediately instead of starting hidden in tray")
    parser.add_argument("--minimized", "--tray", action="store_true", dest="minimized", help="Start hidden in Windows System Tray (default)")
    parser.add_argument("--no-elevate", action="store_true", help="Skip automatic Administrator UAC elevation")
    args, remaining = parser.parse_known_args()

    if not args.no_elevate and ensure_admin_elevation():
        sys.exit(0)
    if os.name == "nt" and not args.no_elevate and os.environ.get("VOICEAUTH_NO_ELEVATE") != "1" and not is_user_admin():
        # Never fall back to standard user mode if elevation was declined or failed
        sys.exit(1)

    _cleanup_legacy_startup_uac()

    handles = _signal_existing_tray_instance()
    if os.name == "nt" and handles is None:
        # Existing tray instance was signaled to restore
        sys.exit(0)

    start_hidden = True if (args.minimized or not args.show) else False
    app = EnrollmentApp(start_minimized=start_hidden, single_instance_handles=handles)
    if args.tab in dict(NAV_ITEMS):
        app.show_view(args.tab)
    app.mainloop()

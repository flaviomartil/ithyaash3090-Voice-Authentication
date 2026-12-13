// Interactive Portal Logic: Direct Release Assets, Pipeline Explorer, Lock Screen Simulator, and GitHub Issues
const REPO = "ithyaash3090/Voice-Authentication";

const PIPELINE_STAGES = [
  {
    title: "1. Windows 11 LogonUI Tile",
    file: "credential_provider/VoiceCredentialProvider.cpp",
    latency: "< 1 ms COM activation",
    description:
      "Registers as a V2 Windows Credential Provider (ICredentialProviderSetUserArray + ICredentialProviderCredential2) with CREDENTIAL_PROVIDER_NO_DEFAULT so Windows Hello Face, PIN, and Password stay active alongside the monochrome Fluent microphone tile."
  },
  {
    title: "2. Non-Blocking Named Pipe IPC",
    file: "credential_provider/NamedPipeClient.cpp -> \\\\.\\pipe\\VoiceAuthPipe",
    latency: "0.12 ms median connect",
    description:
      "Opens the pipe with FILE_FLAG_OVERLAPPED and marshals all UI updates safely onto LogonUI's STA thread via a hidden message-only window, ensuring tile switches never hang or crash Windows LogonUI."
  },
  {
    title: "3. Session 0 WASAPI Capture",
    file: "service/AudioSessionCapture.cs",
    latency: "16 kHz 16-bit Mono PCM",
    description:
      "Captures microphone streams under NT AUTHORITY\\LocalSystem before user desktop logon. Automatically selects active microphone array channels and resamples native 44.1/48 kHz frames into clean 16 kHz mono PCM."
  },
  {
    title: "4. Offline Local AI Verification",
    file: "scripts/service_auth_worker.py & core_engine/",
    latency: "~280 ms end-to-end CPU",
    description:
      "Runs WebRTC VAD trimming, utterance gain normalization, strict Vosk offline exact-phrase matching (>= 0.82), quantized ECAPA-TDNN multi-modulation template scoring, and spectral liveness anti-replay filtering."
  },
  {
    title: "5. Hardware DPAPI Vault",
    file: "service/CredentialVault.cs",
    latency: "LocalMachine CryptProtectData",
    description:
      "Retrieves encrypted Windows account secrets from service/vault.dat bound to local hardware entropy (MachineGuid, MachineName, OS version) strictly after biometric verification succeeds."
  },
  {
    title: "6. CredPack LSA Unlock",
    file: "credential_provider/VoiceCredential.cpp",
    latency: "CredPackAuthenticationBufferW",
    description:
      "Packages the verified credential with cross-process relative offsets via CredPackAuthenticationBufferW for Windows LSA, clears plaintext buffers immediately with SecureZeroMemory, and unlocks the desktop."
  }
];

const FALLBACK_OPEN_ISSUES = [
  { number: 134, title: "Issue 43: End-to-End Customer Flow QA (Website -> Installer -> GUI -> Lock Screen)", assignee: "rohitravi24" },
  { number: 135, title: "Issue 67: Session 0 Service WASAPI Fallback Sync With Tested User Microphone", assignee: "rohitravi24" },
  { number: 136, title: "Issue 69: Pre-Logon Lock Screen Status Telemetry & Latency Benchmark Harness", assignee: "rohitravi24" },
  { number: 137, title: "Issue 70: Offline Vosk Grammar Hint Mode for Strict Passphrase Precision", assignee: "rohitravi24" }
];

function initPipelineExplorer() {
  const buttons = document.querySelectorAll(".pipe-btn");
  const titleEl = document.getElementById("pipe-title");
  const metaEl = document.getElementById("pipe-meta");
  const descEl = document.getElementById("pipe-desc");
  if (!buttons.length || !titleEl || !metaEl || !descEl) return;

  function renderStage(index) {
    const stage = PIPELINE_STAGES[index];
    if (!stage) return;
    buttons.forEach((b, i) => b.classList.toggle("active", i === index));
    titleEl.textContent = stage.title;
    metaEl.textContent = `${stage.file} | ${stage.latency}`;
    descEl.textContent = stage.description;
  }

  buttons.forEach((btn, idx) => {
    btn.addEventListener("click", () => renderStage(idx));
  });
  renderStage(0);
}

const RELEASE_NOTES_DATA = {
  "v3.0.1": {
    title: "v3.0.1 (Latest)",
    badge: "Latest Recommended",
    highlights: [
      "Added AudioSrv/AudioEndpointBuilder boot dependencies and deferred WASAPI fallback so VoiceAuthService never goes offline after a Windows restart.",
      "Lowered C# speech RMS gate to 0.003 and auto-reselects capture device so quieter laptop mics never get 'No speech detected'.",
      "Fixed false MULTI_VOICE rejections caused by single-speaker room echo/fan noise.",
      "Lowered Lock Screen speaker threshold to 0.46 (and Vosk phrase gate to 0.65) so natural 6-7h voice tone drift unlocks reliably.",
      "Added boot-time tray icon NIM_ADD retry + 8-second logon delay so VoiceAuth always appears in the system tray as Administrator after restart.",
      "Faster 550ms post-speech voice capture, Microsoft Account SAM/MSV1_0 unlock fix, and automatic DevicePasswordLessBuildVersion = 0 setup."
    ],
    exeUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v3.0.1/VoiceAuth-Setup.exe",
    zipUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v3.0.1/VoiceAuth-Win11-Setup.zip",
    shaUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v3.0.1/SHA256SUMS.txt",
    ghUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/tag/v3.0.1"
  },
  "v3.0.0": {
    title: "v3.0.0 (Previous Stable)",
    badge: "Previous Stable",
    highlights: [
      "Standalone GUI installer (VoiceAuth-Setup.exe) and clean portable archive (VoiceAuth-Win11-Setup.zip) with SHA256SUMS.txt.",
      "Fixed 0.60 speaker verification threshold (sensitivity mode dropdown removed) alongside strict >= 0.82 exact passphrase matching.",
      "Windows 11 Lock Screen enlarged 128x128 RGBA PNG microphone tile icon via ICredentialProviderCredential3::GetBitmapBufferValue with transparent background.",
      "Mandatory 2-second mic VU pre-test, one-click Auto-Detect Mic, multi-modulation 5-6 take enrollment, and in-app Repair & Settings updater.",
      "Governance with @ithyaash3090 and @rohitravi24 as Owners in .github/CODEOWNERS."
    ],
    exeUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v3.0.0/VoiceAuth-Setup.exe",
    zipUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v3.0.0/VoiceAuth-Win11-Setup.zip",
    shaUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v3.0.0/SHA256SUMS.txt",
    ghUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/tag/v3.0.0"
  },
  "v2.0.1": {
    title: "v2.0.1 (Previous Stable)",
    badge: "Previous Stable",
    highlights: [
      "Standalone VoiceAuth-Setup.exe installer and portable VoiceAuth-Win11-Setup.zip with updated SHA256SUMS.txt.",
      "Monochrome white microphone tile icon rendered in 32-bit BGRA for Windows 11 Sign-in options.",
      "Official download website, customer guide, and contributor portal under docs/.",
      "Eliminated MSYS2 nul artifact issue from credential_provider/Makefile clean target.",
      "Automated Windows 11 CI build and release packaging workflow with SHA256SUMS.txt."
    ],
    exeUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v2.0.1/VoiceAuth-Setup.exe",
    zipUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v2.0.1/VoiceAuth-Win11-Setup.zip",
    shaUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v2.0.1/SHA256SUMS.txt",
    ghUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/tag/v2.0.1"
  },
  "v2.0.0": {
    title: "v2.0.0 (Initial Win11)",
    badge: "Initial Win11 Release",
    highlights: [
      "Offline dual-factor biometric engine: WebRTC VAD, Vosk speech recognizer, ECAPA-TDNN speaker verifier, and spectral liveness filter.",
      "LocalSystem Windows background daemon (VoiceAuthService.exe) with Session 0 WASAPI capture and hardware-bound DPAPI vault.",
      "Native C++ V2 Credential Provider (VoiceCredentialProvider.dll) coexisting with Windows Hello Face, PIN, and Password.",
      "Desktop enrollment wizard with cross-take consistency checks."
    ],
    zipUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v2.0.0/VoiceAuth-Win11-Setup.zip",
    shaUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/download/v2.0.0/SHA256SUMS.txt",
    ghUrl: "https://github.com/ithyaash3090/Voice-Authentication/releases/tag/v2.0.0"
  }
};

function showToast(msg) {
  const toast = document.getElementById("portal-toast");
  if (!toast) return;
  toast.textContent = msg;
  toast.classList.add("show");
  clearTimeout(toast._tid);
  toast._tid = setTimeout(() => toast.classList.remove("show"), 2600);
}

function initVoiceAuraBackground() {
  let canvas = document.getElementById("voice-aura-canvas");
  if (!canvas) {
    canvas = document.createElement("canvas");
    canvas.id = "voice-aura-canvas";
    canvas.className = "site-aura-canvas";
    canvas.setAttribute("aria-hidden", "true");
    document.body.prepend(canvas);
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  let width = 0;
  let height = 0;
  let dpr = 1;
  let phase = 0;
  let lightMix = document.documentElement.dataset.theme === "light" ? 1 : 0;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  resize();
  window.addEventListener("resize", resize);

  const tracks = [
    { yFrac: 0.76, amp: 24, freq: 2.1, speed: 0.7, alpha: 0.14 },
    { yFrac: 0.79, amp: 17, freq: 3.1, speed: -0.55, alpha: 0.10 },
    { yFrac: 0.82, amp: 28, freq: 1.6, speed: 0.45, alpha: 0.12 },
    { yFrac: 0.85, amp: 14, freq: 3.8, speed: -0.75, alpha: 0.08 },
    { yFrac: 0.88, amp: 20, freq: 2.5, speed: 0.6, alpha: 0.09 }
  ];

  function draw() {
    ctx.clearRect(0, 0, width, height);
    phase += 0.011;
    const targetMix = document.documentElement.dataset.theme === "light" ? 1 : 0;
    lightMix += (targetMix - lightMix) * 0.07;

    // Smooth color lerp between clean neutral graphite steel-blue and daylight slate
    const r = Math.round(118 + (45 - 118) * lightMix);
    const g = Math.round(162 + (88 - 162) * lightMix);
    const b = Math.round(218 + (152 - 218) * lightMix);

    for (let t = 0; t < tracks.length; t++) {
      const tr = tracks[t];
      const cy = height * tr.yFrac;
      ctx.beginPath();
      const step = Math.max(10, Math.floor(width / 90));
      for (let x = 0; x <= width; x += step) {
        const nx = x / Math.max(width, 1);
        const env = Math.sin(nx * Math.PI);
        const envelope = env * env;
        const y =
          cy +
          envelope *
            (Math.sin(nx * Math.PI * tr.freq + phase * tr.speed + t * 0.9) * tr.amp +
              Math.cos(nx * Math.PI * (tr.freq * 1.45) - phase * tr.speed * 0.65) * (tr.amp * 0.42));
        if (x === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = `rgba(${r}, ${g}, ${b}, ${tr.alpha})`;
      ctx.lineWidth = 1.2;
      ctx.stroke();
    }

    requestAnimationFrame(draw);
  }

  requestAnimationFrame(draw);
}

function initInfiniteHeroTelemetry() {
  const pill = document.getElementById("hero-live-stage");
  if (!pill) return;
  const stages = [
    "16 kHz WASAPI Active",
    "Vosk Phrase >= 0.82 Gate",
    "ECAPA-TDNN >= 0.60 Match",
    "Spectral Liveness Validated",
    "CredPack LSA Ready"
  ];
  let idx = 0;
  setInterval(() => {
    idx = (idx + 1) % stages.length;
    pill.textContent = stages[idx];
  }, 2000);
}

function initLockScreenSimulator() {
  const statusEl = document.getElementById("sim-status");
  const simBtn = document.getElementById("sim-voice-btn");
  const loopBadge = document.getElementById("sim-loop-badge");
  const optionBtns = document.querySelectorAll(".signin-option-btn");
  if (!statusEl || !simBtn) return;

  let timerIds = [];
  let autoLoopTimer = null;

  function clearTimers() {
    timerIds.forEach((id) => clearTimeout(id));
    timerIds = [];
    if (autoLoopTimer) {
      clearTimeout(autoLoopTimer);
      autoLoopTimer = null;
    }
  }

  function setStatus(text, mode) {
    statusEl.textContent = text;
    statusEl.className = "lock-status" + (mode ? " " + mode : "");
  }

  function runVoiceSequence(fromAutoLoop) {
    clearTimers();
    optionBtns.forEach((b) => b.classList.toggle("active", b.dataset.mode === "voice"));
    if (loopBadge) loopBadge.textContent = fromAutoLoop ? "Live Loop" : "Interactive";
    const eqEl = document.getElementById("hero-eq");
    if (eqEl) eqEl.classList.add("active");
    setStatus('MIC OPEN - Speak NOW: "hello welcome back"', "listening");
    timerIds.push(setTimeout(() => setStatus("Vosk Phrase Matched (0.94 >= 0.82)...", "listening"), 1300));
    timerIds.push(setTimeout(() => setStatus("ECAPA-TDNN Score 0.69 >= 0.60 Threshold", "listening"), 2600));
    timerIds.push(
      setTimeout(() => {
        if (eqEl) eqEl.classList.remove("active");
        setStatus("Voice verified! Unlocking Windows via CredPack LSA...", "verified");
        autoLoopTimer = setTimeout(() => runVoiceSequence(true), 3000);
      }, 3900)
    );
  }

  optionBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      clearTimers();
      optionBtns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      if (loopBadge) loopBadge.textContent = "Interactive";
      const mode = btn.dataset.mode;
      if (mode === "voice") {
        runVoiceSequence(false);
      } else {
        if (mode === "face") {
          setStatus("Windows Hello Face active. Switch back to Microphone anytime.", "");
        } else if (mode === "pin") {
          setStatus("Windows Hello PIN ready. Voice runs as a coexisting Sign-in option.", "");
        } else {
          setStatus("Password fallback ready. 3 failed voice checks fall back safely to PIN/Password.", "");
        }
        autoLoopTimer = setTimeout(() => runVoiceSequence(true), 5500);
      }
    });
  });

  simBtn.addEventListener("click", () => runVoiceSequence(false));

  // Start infinite G-Helper-style live lock screen loop immediately on load
  runVoiceSequence(true);
}

function initCopyButtons() {
  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const targetId = btn.getAttribute("data-copy-target");
      const target = document.getElementById(targetId);
      if (!target) return;
      try {
        await navigator.clipboard.writeText(target.textContent.trim());
        const old = btn.textContent;
        btn.textContent = "Copied";
        setTimeout(() => {
          btn.textContent = old;
        }, 1600);
      } catch (_) {
        btn.textContent = "Copy manually";
      }
    });
  });
}

async function fetchGitHubRepoStats() {
  const starsEl = document.getElementById("stat-stars");
  const forksEl = document.getElementById("stat-forks");
  const issuesEl = document.getElementById("stat-issues");
  if (!starsEl && !forksEl && !issuesEl) return;

  const applyStats = (repo) => {
    if (starsEl) starsEl.textContent = String(repo.stargazers_count ?? 0);
    if (forksEl) forksEl.textContent = String(repo.forks_count ?? 0);
    if (issuesEl) issuesEl.textContent = String(repo.open_issues_count ?? 0);
  };

  try {
    const res = await fetch(`https://api.github.com/repos/${REPO}`, { cache: "no-store" });
    if (res.ok) {
      applyStats(await res.json());
      return;
    }
  } catch (_) {
    // Fall back to static repo snapshot when private or offline
  }

  try {
    const fallbackRes = await fetch("stats.json", { cache: "no-store" });
    if (fallbackRes.ok) {
      applyStats(await fallbackRes.json());
      return;
    }
  } catch (_) {
    // Fall back to baseline numbers below
  }

  applyStats({ stargazers_count: 3, forks_count: 0, open_issues_count: 0 });
}

if (typeof document !== "undefined") {
  setInterval(() => {
    if (document.visibilityState === "visible") {
      fetchGitHubRepoStats();
    }
  }, 60000);
}

function applyAssetTargets({ exeUrl, exeName, zipUrl, zipName, shaUrl, releaseLabel, sizeLabel }) {
  const releaseTagEl = document.getElementById("release-version");
  const releaseSizeEl = document.getElementById("release-size");
  const primaryUrl = exeUrl || zipUrl;
  const primaryName = exeUrl ? (exeName || "VoiceAuth-Setup.exe") : (zipName || "VoiceAuth-Win11-Setup.zip");

  document.querySelectorAll('#download-exe-btn, [data-latest-asset="exe"]').forEach((btn) => {
    if (!primaryUrl) return;
    btn.href = primaryUrl;
    btn.setAttribute("download", primaryName);
    if (!exeUrl && zipUrl && btn.id === "download-exe-btn") {
      btn.textContent = "Download for Windows 11 (Portable ZIP)";
    }
  });

  document.querySelectorAll('#download-win11-btn, [data-latest-asset="zip"]').forEach((btn) => {
    if (!zipUrl) return;
    btn.href = zipUrl;
    btn.setAttribute("download", zipName || "VoiceAuth-Win11-Setup.zip");
  });

  document.querySelectorAll('#sha-link, [data-latest-asset="sha"]').forEach((shaLink) => {
    if (!shaUrl) return;
    shaLink.href = shaUrl;
    shaLink.setAttribute("download", "SHA256SUMS.txt");
  });

  if (releaseTagEl && releaseLabel) {
    releaseTagEl.textContent = releaseLabel;
  }
  if (releaseSizeEl && sizeLabel) {
    releaseSizeEl.textContent = sizeLabel;
  }
}

async function fetchGitHubReleaseAndIssues() {
  const isLocalHost = ["127.0.0.1", "localhost"].includes(window.location.hostname);

  if (isLocalHost) {
    try {
      const localRes = await fetch("/downloads/manifest.json");
      if (localRes.ok) {
        const manifest = await localRes.json();
        const exeUrl = manifest.exe ? manifest.exe.url : null;
        const zipUrl = manifest.zip ? manifest.zip.url : null;
        const shaUrl = manifest.sha ? manifest.sha.url : null;
        const sizeLabel = "Win 11 \u00B7 x64";
        applyAssetTargets({
          exeUrl,
          exeName: manifest.exe ? manifest.exe.name : null,
          zipUrl,
          zipName: manifest.zip ? manifest.zip.name : null,
          shaUrl,
          releaseLabel: `Current Build: ${manifest.tag || "local-main"}`,
          sizeLabel,
        });
        const resolvedUrls = manifest.versions || {};
        document.querySelectorAll('[data-version-asset]').forEach((el) => {
          const spec = (el.getAttribute("data-version-asset") || "").split(":");
          const ver = spec[0];
          const kind = spec[1];
          const asset = resolvedUrls[ver] && resolvedUrls[ver][kind];
          if (asset && asset.url) {
            el.href = asset.url;
          }
        });
        if (manifest.versions) {
          Object.keys(manifest.versions).forEach((v) => {
            if (RELEASE_NOTES_DATA[v]) {
              if (manifest.versions[v].exe) RELEASE_NOTES_DATA[v].exeUrl = manifest.versions[v].exe.url;
              if (manifest.versions[v].zip) RELEASE_NOTES_DATA[v].zipUrl = manifest.versions[v].zip.url;
              if (manifest.versions[v].sha) RELEASE_NOTES_DATA[v].shaUrl = manifest.versions[v].sha.url;
            }
          });
        }
      }
    } catch (_) {
      // Continue to GitHub release fallback if running simple static server without /downloads/manifest.json
    }
  }

  const exeBtn = document.getElementById("download-exe-btn");
  const zipBtn = document.getElementById("download-win11-btn");

  if (!isLocalHost && (exeBtn || zipBtn)) {
    try {
      const res = await fetch(`https://api.github.com/repos/${REPO}/releases/latest`);
      if (res.ok) {
        const data = await res.json();
        const assets = data.assets || [];
        const exeAsset = assets.find((a) => /VoiceAuth-Setup\.exe$/i.test(a.name) || a.name.endsWith(".exe"));
        const zipAsset = assets.find((a) => a.name.endsWith(".zip"));
        const shaAsset = assets.find((a) => a.name === "SHA256SUMS.txt");
        const primaryAsset = exeAsset || zipAsset;
        applyAssetTargets({
          exeUrl: exeAsset ? exeAsset.browser_download_url : null,
          exeName: exeAsset ? exeAsset.name : null,
          zipUrl: zipAsset ? zipAsset.browser_download_url : null,
          zipName: zipAsset ? zipAsset.name : null,
          shaUrl: shaAsset ? shaAsset.browser_download_url : null,
          releaseLabel: data.tag_name ? `Current Release: ${data.tag_name}` : null,
          sizeLabel: "Win 11 \u00B7 x64",
        });
      }
    } catch (_) {
      // Keep direct /releases/latest/download/* fallback URLs offline
    }
  }

  const issueContainer = document.getElementById("open-issues-grid");
  if (!issueContainer) return;

  let issues = null;
  try {
    const res = await fetch(`https://api.github.com/repos/${REPO}/issues?state=open&per_page=8`);
    if (res.ok) {
      const live = await res.json();
      issues = live
        .filter((item) => !item.pull_request)
        .map((i) => ({
          number: i.number,
          title: i.title,
          assignee: i.assignee ? i.assignee.login : "open",
          url: i.html_url
        }));
    }
  } catch (_) {
    issues = FALLBACK_OPEN_ISSUES;
  }

  if (!issues || issues.length === 0) {
    issueContainer.innerHTML = `
      <div class="issue-card" style="grid-column: 1 / -1;">
        <div class="issue-card-meta">
          <span>Active Sprint Up to Date</span>
          <span>Open for Community Proposals</span>
        </div>
        <a href="https://github.com/${REPO}/issues/new/choose" target="_blank" rel="noopener noreferrer">
          No open backlog items right now — open a Feature Request or Bug Report on GitHub to contribute.
        </a>
      </div>
    `;
    return;
  }

  issueContainer.innerHTML = issues
    .map((issue) => {
      const url = issue.url || `https://github.com/${REPO}/issues/${issue.number}`;
      return `
        <div class="issue-card">
          <div class="issue-card-meta">
            <span>Issue #${issue.number}</span>
            <span>Assignee: @${issue.assignee}</span>
          </div>
          <a href="${url}" target="_blank" rel="noopener noreferrer">${issue.title}</a>
        </div>
      `;
    })
    .join("");
}

function initFaqAccordion() {
  document.querySelectorAll(".accordion-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = btn.closest(".accordion-item");
      if (!item) return;
      item.classList.toggle("open");
    });
  });
}

function initPortalModalsAndActions() {
  const modal = document.getElementById("portal-modal");
  const titleEl = document.getElementById("portal-modal-title");
  const bodyEl = document.getElementById("portal-modal-body");
  const footEl = document.getElementById("portal-modal-foot");
  const closeBtn = document.getElementById("portal-modal-close");

  let lastTrigger = null;

  if (modal && !modal.classList.contains("open")) {
    modal.setAttribute("aria-hidden", "true");
  }

  function closeModal() {
    if (!modal || !modal.classList.contains("open")) return;
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
    const trigger = lastTrigger;
    lastTrigger = null;
    if (
      trigger &&
      typeof trigger.focus === "function" &&
      (typeof document.contains !== "function" || document.contains(trigger))
    ) {
      trigger.focus();
    }
  }

  function openModal(title, bodyHtml, footHtml, trigger) {
    if (!modal || !titleEl || !bodyEl || !footEl) return;
    // Remember the element that opened the modal so closing it
    // (via Escape, Close, or a backdrop click) can restore focus
    // to the trigger button for keyboard users.
    if (trigger) {
      lastTrigger = trigger;
    } else if (
      document.activeElement &&
      document.activeElement !== document.body &&
      !modal.contains(document.activeElement)
    ) {
      lastTrigger = document.activeElement;
    }
    titleEl.textContent = title;
    bodyEl.innerHTML = bodyHtml;
    footEl.innerHTML = footHtml;
    modal.classList.add("open");
    modal.removeAttribute("aria-hidden");
    if (closeBtn && typeof closeBtn.focus === "function") {
      closeBtn.focus();
    }
  }

  if (closeBtn) closeBtn.addEventListener("click", closeModal);
  if (modal) {
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeModal();
    });
  }
  function onEscapeKeydown(e) {
    if (e.key === "Escape" || e.key === "Esc" || e.keyCode === 27 || e.which === 27) {
      closeModal();
    }
  }
  document.addEventListener("keydown", onEscapeKeydown);
  if (typeof window !== "undefined") window.addEventListener("keydown", onEscapeKeydown);
  if (modal) modal.addEventListener("keydown", onEscapeKeydown);

  document.querySelectorAll("[data-release-notes]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ver = btn.getAttribute("data-release-notes");
      const rel = RELEASE_NOTES_DATA[ver];
      if (!rel) return;
      const items = rel.highlights.map((h) => `<li>${h}</li>`).join("");
      const primaryUrl = rel.exeUrl || rel.zipUrl;
      const primaryLabel = rel.exeUrl ? `Download ${ver} Setup (.exe)` : `Download ${ver} (.zip)`;
      const primaryDownload = rel.exeUrl ? `VoiceAuth-Setup-${ver}.exe` : `VoiceAuth-Win11-Setup-${ver}.zip`;
      const bodyHtml = `
        <p style="margin-bottom:10px;"><strong>Status:</strong> ${rel.badge}</p>
        <p style="margin-bottom:6px; font-weight:650;">What changed in ${ver}:</p>
        <ul>${items}</ul>
        <p style="font-size:0.84rem; color:var(--muted);">Verify downloads against <strong>SHA256SUMS.txt</strong> after downloading.</p>
      `;
      const footHtml = `
        <a class="btn btn-secondary btn-sm" href="${rel.shaUrl}" download="SHA256SUMS-${ver}.txt">Download SHA256SUMS.txt</a>
        ${rel.exeUrl && rel.zipUrl ? `<a class="btn btn-secondary btn-sm" href="${rel.zipUrl}" download="VoiceAuth-Win11-Setup-${ver}.zip">Portable ZIP</a>` : ""}
        <a class="btn btn-primary btn-sm" href="${primaryUrl}" download="${primaryDownload}">${primaryLabel}</a>
      `;
      openModal(`Release Notes — ${rel.title}`, bodyHtml, footHtml, btn);
    });
  });

  document.querySelectorAll("[data-doc-modal]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const key = btn.getAttribute("data-doc-modal");
      if (key === "BRANCH_CONTRIBUTE") {
        openModal(
          "Branch-Only Contribution Policy",
          `<p style="margin-bottom:10px;">Create a branch, run tests, and open a Pull Request for Owners review (<strong>@ithyaash3090</strong> &amp; <strong>@rohitravi24</strong>).</p>
           <pre>git checkout -b feat/your-change
python -m unittest discover -s enrollment_app -p "test_*.py"
git commit -am "feat: describe change"
git push -u origin feat/your-change</pre>`,
          `<button class="btn btn-primary btn-sm" type="button" id="copy-branch-cmd-btn">Copy Branch Command</button>`,
          btn
        );
        const cp = document.getElementById("copy-branch-cmd-btn");
        if (cp) {
          cp.addEventListener("click", async () => {
            try {
              await navigator.clipboard.writeText("git checkout -b feat/your-change");
              showToast("Copied branch command!");
            } catch (_) {
              showToast("Select and copy command manually.");
            }
          });
        }
        return;
      }

      let content = "";
      try {
        const res = await fetch(`/api/docs/${encodeURIComponent(key)}`);
        if (res.ok) content = await res.text();
      } catch (_) {}

      if (!content) {
        if (key === "CODEOWNERS") {
          content = "# Repository Owners\n* @ithyaash3090 @rohitravi24\n";
        } else if (key === "CONTRIBUTING.md") {
          content = "Direct pushes to main are blocked for all accounts. Create a feature branch and open a Pull Request approved by @ithyaash3090 or @rohitravi24.";
        } else {
          content = "100% offline processing. Credentials stored only inside hardware-bound Windows DPAPI vault (service/vault.dat).";
        }
      }
      const escaped = content.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
      openModal(key, `<pre>${escaped}</pre>`, `<button class="btn btn-secondary btn-sm" type="button" id="modal-done-btn">Done</button>`, btn);
      const doneBtn = document.getElementById("modal-done-btn");
      if (doneBtn) doneBtn.addEventListener("click", closeModal);
    });
  });

  document.querySelectorAll('a[download]').forEach((link) => {
    link.addEventListener("click", () => {
      const name = link.getAttribute("download") || "package";
      showToast(`Starting download: ${name}`);
    });
  });
}

function applyTheme(theme) {
  const mode = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = mode;
  try {
    localStorage.setItem("voiceauth-theme", mode);
  } catch (_) {}

  const btn = document.getElementById("lantern-theme-btn");
  if (!btn) return;
  const isLight = mode === "light";
  btn.setAttribute("aria-pressed", String(isLight));
  btn.title = isLight ? "Pull lamp for Dark Mode" : "Pull lamp for Light Mode";
  const tag = btn.querySelector(".lantern-tag");
  if (tag) tag.textContent = isLight ? "Light Mode" : "Dark Mode";
  const shade = btn.querySelector(".lantern-shade");
  if (shade) {
    shade.setAttribute("fill", isLight ? "#f59e0b" : "#21262d");
    shade.setAttribute("stroke", isLight ? "#b45309" : "#6e7681");
  }
  const core = btn.querySelector(".lantern-glow-core");
  if (core) {
    core.setAttribute("fill", isLight ? "#fde047" : "#58a6ff");
  }
  const rim = btn.querySelector(".lantern-rim-glow");
  if (rim) {
    rim.setAttribute("stroke", isLight ? "rgba(253, 224, 71, 0.85)" : "rgba(88, 166, 255, 0.55)");
  }
}

function initLanternThemeToggle() {
  let saved = "dark";
  try {
    saved = localStorage.getItem("voiceauth-theme") || "dark";
  } catch (_) {}

  if (!document.getElementById("lantern-theme-btn")) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "lantern-theme-btn";
    btn.className = "lantern-pull-btn";
    btn.setAttribute("aria-label", "Pull hanging pendant lamp to switch Light or Dark mode");
    btn.innerHTML = `
      <svg class="lantern-cord" width="92" height="310" viewBox="0 0 92 310" fill="none" aria-hidden="true">
        <circle cx="46" cy="2" r="3.5" fill="#475569"/>
        <path id="lantern-wire-path" class="lantern-hit" d="M 46 2 Q 46 115 46 228" stroke="#8b949e" stroke-width="2.1" stroke-linecap="round" fill="none"/>
        <g id="lantern-pendant-head" class="lantern-glass lantern-hit" transform="translate(46, 228) rotate(0)">
          <rect x="-4" y="-3" width="8" height="6" rx="2" fill="#475569"/>
          <path class="lantern-shade" d="M -6 3 C -8 10, -16 15, -17 24 L -13 28 Q 0 33 13 28 L 17 24 C 16 15, 8 10, 6 3 Z" fill="#21262d" stroke="#6e7681" stroke-width="1.6" stroke-linejoin="round"/>
          <path class="lantern-glow-core" d="M -7 27 Q 0 38 7 27 Q 0 30 -7 27 Z" fill="#58a6ff"/>
          <path class="lantern-rim-glow" d="M -13 27 Q 0 32 13 27" stroke="rgba(88, 166, 255, 0.55)" stroke-width="1.4" stroke-linecap="round"/>
          <path d="M -3 11 Q 0 8 3 11" stroke="rgba(255,255,255,0.28)" stroke-width="1.1" stroke-linecap="round"/>
        </g>
      </svg>
      <span class="lantern-tag">Dark Mode</span>
    `;
    document.body.appendChild(btn);

    const waveRing = document.createElement("div");
    waveRing.className = "lantern-wave-ring";
    document.body.appendChild(waveRing);

    const wirePath = btn.querySelector("#lantern-wire-path");
    const pendantHead = btn.querySelector("#lantern-pendant-head");

    // Longer 2D Dual-Pendulum Spring Kinetics + Scroll Momentum
    const restLen = 228;
    let angle = 0;
    let angVel = 0;
    let headAngle = 0;
    let headAngVel = 0;
    let stretch = 0;
    let stretchVel = 0;
    let midLagX = 46;
    let isDragging = false;
    let startX = 0;
    let startY = 0;
    let dragged = false;
    let timeAcc = 0;
    let lastScrollY = window.scrollY || 0;

    window.addEventListener("scroll", () => {
      const curY = window.scrollY || 0;
      const dy = curY - lastScrollY;
      lastScrollY = curY;
      angVel += Math.max(-0.025, Math.min(0.025, dy * 0.00032));
    }, { passive: true });

    function renderPhysics() {
      timeAcc += 0.016;
      if (!isDragging) {
        const breeze = Math.sin(timeAcc * 1.1) * 0.00055 + Math.cos(timeAcc * 2.2) * 0.00024;
        const angAcc = -0.044 * angle - 0.026 * angVel + breeze;
        angVel = (angVel + angAcc) * 0.988;
        angle += angVel;

        const stretchAcc = -0.15 * stretch - 0.12 * stretchVel;
        stretchVel = (stretchVel + stretchAcc) * 0.91;
        stretch += stretchVel;
      }

      // Coupled secondary head pendulum for natural trailing lag
      const headAcc = (angle - headAngle) * 0.16 - 0.14 * headAngVel - angVel * 0.32;
      headAngVel = (headAngVel + headAcc) * 0.92;
      headAngle += headAngVel;

      const len = restLen + stretch;
      const tipX = 46 + Math.sin(angle) * len;
      const tipY = 2 + Math.cos(angle) * len;

      const targetMidX = 46 + Math.sin(angle * 0.52) * (len * 0.5) - angVel * 64;
      midLagX += (targetMidX - midLagX) * 0.34;
      const ctrlY = 2 + (tipY - 2) * 0.53;

      if (wirePath) {
        wirePath.setAttribute("d", `M 46 2 Q ${midLagX.toFixed(2)} ${ctrlY.toFixed(2)} ${tipX.toFixed(2)} ${tipY.toFixed(2)}`);
      }
      if (pendantHead) {
        const deg = (-headAngle * 180) / Math.PI * 1.25;
        pendantHead.setAttribute("transform", `translate(${tipX.toFixed(2)}, ${tipY.toFixed(2)}) rotate(${deg.toFixed(2)})`);
      }

      requestAnimationFrame(renderPhysics);
    }

    requestAnimationFrame(renderPhysics);

    btn.addEventListener("pointerdown", (e) => {
      if (!e.target.closest(".lantern-hit")) return;
      isDragging = true;
      dragged = false;
      startX = e.clientX;
      startY = e.clientY;
      btn.setPointerCapture(e.pointerId);
    });

    btn.addEventListener("pointermove", (e) => {
      if (!isDragging) return;
      const dx = e.clientX - startX;
      const dy = e.clientY - startY;
      if (Math.abs(dx) > 4 || Math.abs(dy) > 4) dragged = true;
      const clampedAngle = Math.max(-0.56, Math.min(0.56, dx / 210));
      const clampedStretch = Math.max(-12, Math.min(64, dy));
      angVel = (clampedAngle - angle) * 0.42;
      angle = clampedAngle;
      stretchVel = (clampedStretch - stretch) * 0.34;
      stretch = clampedStretch;
    });

    function releasePull(e) {
      if (!isDragging) return;
      const pullDist = e.clientY - startY;
      isDragging = false;
      if (!dragged) {
        stretchVel = 10.5;
        angVel += (Math.random() > 0.5 ? 1 : -1) * 0.09;
        triggerToggle();
      } else if (pullDist >= 10) {
        stretchVel = -4.8;
        angVel += 0.06;
        triggerToggle();
      }
    }

    btn.addEventListener("pointerup", releasePull);
    btn.addEventListener("pointercancel", () => {
      isDragging = false;
    });
    btn.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        stretchVel = 10.5;
        angVel += 0.085;
        triggerToggle();
      }
    });

    function triggerToggle() {
      const rect = pendantHead ? pendantHead.getBoundingClientRect() : btn.getBoundingClientRect();
      const lx = Math.round(rect.left + rect.width / 2);
      const ly = Math.round(rect.top + rect.height / 2);
      document.documentElement.style.setProperty("--lantern-x", `${lx}px`);
      document.documentElement.style.setProperty("--lantern-y", `${ly}px`);

      waveRing.style.left = `${lx}px`;
      waveRing.style.top = `${ly}px`;
      waveRing.classList.remove("active");
      void waveRing.offsetWidth;
      waveRing.classList.add("active");

      const cur = document.documentElement.dataset.theme === "light" ? "light" : "dark";
      const next = cur === "light" ? "dark" : "light";
      const msg = next === "light" ? "Switched to Light Mode" : "Switched to Dark Mode";

      if (typeof document.startViewTransition === "function") {
        document.startViewTransition(() => applyTheme(next));
      } else {
        applyTheme(next);
      }
      showToast(msg);
    }
  }

  applyTheme(saved);
}

document.addEventListener("DOMContentLoaded", () => {
  initLanternThemeToggle();
  initVoiceAuraBackground();
  initPipelineExplorer();
  initInfiniteHeroTelemetry();
  initLockScreenSimulator();
  initCopyButtons();
  initFaqAccordion();
  initPortalModalsAndActions();
  fetchGitHubRepoStats();
  fetchGitHubReleaseAndIssues();

  const copyShaBtn = document.getElementById("copy-sha-btn");
  if (copyShaBtn) {
    copyShaBtn.addEventListener("click", async () => {
      const cmd = "Get-FileHash VoiceAuth-Setup.exe -Algorithm SHA256";
      try {
        await navigator.clipboard.writeText(cmd);
        showToast("Copied PowerShell SHA-256 check command");
      } catch (_) {
        showToast(cmd);
      }
    });
  }
});

import { MovementTracker } from "./tracker.js";
import { BoyCharacter } from "./boyCharacter.js";
import { VoiceListener } from "./voiceInput.js";
import { audio } from "./speech.js";
import { CatchJumpGame, SimonSaysGame, ColorPartyGame, ConfettiSystem } from "./games.js";

// DOM elements
const canvas = document.getElementById("gameCanvas");
const ctx = canvas.getContext("2d");

const videoEl = document.getElementById("webcamVideo");
const overlayCanvas = document.getElementById("trackerOverlayCanvas");
const videoPlaceholder = document.getElementById("videoPlaceholder");
const trackerStatusBadge = document.getElementById("trackerStatusBadge");
const micStatusBadge = document.getElementById("micStatusBadge");

const trackingModeSelect = document.getElementById("trackingModeSelect");
const languageModeSelect = document.getElementById("languageModeSelect");
const sensitivitySlider = document.getElementById("sensitivitySlider");
const cameraToggleBtn = document.getElementById("cameraToggleBtn");
const micToggleBtn = document.getElementById("micToggleBtn");

const stageOverlay = document.getElementById("stageOverlay");
const startHandsFreeBtn = document.getElementById("startHandsFreeBtn");
const startCameraOnlyBtn = document.getElementById("startCameraOnlyBtn");
const repeatVoiceBtn = document.getElementById("repeatVoiceBtn");

const promptEmojiEl = document.getElementById("promptEmoji");
const promptEnEl = document.getElementById("promptEn");
const promptZhEl = document.getElementById("promptZh");
const heardPillEl = document.getElementById("heardPill");
const heardTextEl = document.getElementById("heardText");

const starsCountEl = document.getElementById("starsCount");
const wordsCountEl = document.getElementById("wordsCount");
const learnedChipsEl = document.getElementById("learnedChips");

const pillLane = document.getElementById("pill-lane");
const pillJump = document.getElementById("pill-jump");
const pillSquat = document.getElementById("pill-squat");
const pillHands = document.getElementById("pill-hands");
const energyBarFill = document.getElementById("energyBarFill");
const energyPct = document.getElementById("energyPct");

// Core engines
const tracker = new MovementTracker(videoEl, overlayCanvas);
const voice = new VoiceListener();
const boy = new BoyCharacter();
const confetti = new ConfettiSystem();

let stars = 0;
const learnedMap = new Map();
let currentPrompt = null;
let started = false;

const gameCallbacks = {
  onPrompt: (p) => {
    currentPrompt = p;
    promptEmojiEl.textContent = p.emoji;
    promptEnEl.textContent = p.en;
    promptZhEl.innerHTML = `${p.zh} <span class="pinyin">${p.pinyin || ""}</span>`;
    if (started) {
      audio.speakBilingual(p.speakEn, p.speakZh, { interrupt: false });
    }
  },
  onReward: (wordObj, bonusStars, x, y) => {
    stars += bonusStars;
    starsCountEl.textContent = String(stars);
    confetti.burst(x, y, 30);

    if (!learnedMap.has(wordObj.id)) {
      learnedMap.set(wordObj.id, wordObj);
      wordsCountEl.textContent = String(learnedMap.size);
      renderLearnedChips();
    }
  },
  onVoiceMatched: (label) => {
    heardTextEl.textContent = `✨ ${label}`;
    heardPillEl.classList.add("matched");
    setTimeout(() => heardPillEl.classList.remove("matched"), 1200);
  }
};

const games = {
  catch: new CatchJumpGame(gameCallbacks),
  simon: new SimonSaysGame(gameCallbacks),
  party: new ColorPartyGame(gameCallbacks)
};

let activeGameKey = "catch";
let activeGame = games.catch;

function renderLearnedChips() {
  learnedChipsEl.innerHTML = "";
  for (const w of learnedMap.values()) {
    const chip = document.createElement("span");
    chip.className = "word-chip";
    chip.textContent = `${w.emoji} ${w.en} ${w.zh}`;
    chip.title = "Click to hear again";
    chip.addEventListener("click", () => audio.speakBilingual(w.en, w.zh));
    learnedChipsEl.appendChild(chip);
  }
}

function updateTrackerUI(state) {
  if (!state.cameraActive) {
    trackerStatusBadge.textContent = "Camera Off";
  } else if (state.activeMode === "pose") {
    trackerStatusBadge.textContent = "AI Pose (33 pts)";
  } else {
    trackerStatusBadge.textContent = "Motion Zones";
  }

  const laneLabel = state.lane === -1 ? "Left 左" : state.lane === 1 ? "Right 右" : "Center 中";
  pillLane.textContent = `Zone: ${laneLabel}`;
  pillJump.classList.toggle("active", Boolean(state.jump));
  pillSquat.classList.toggle("active", Boolean(state.squat));
  pillHands.classList.toggle("active", Boolean(state.handsUp));

  const pct = Math.round((state.energy || 0) * 100);
  energyBarFill.style.width = `${pct}%`;
  energyPct.textContent = `${pct}%`;
}

tracker.onUpdate(updateTrackerUI);

voice.onStatus((code, label) => {
  micStatusBadge.textContent = label;
  micToggleBtn.classList.toggle("active", code === "listening");
  micToggleBtn.textContent = code === "listening" ? "🎙️ Mic On" : "🎙️ Mic Off";
});

voice.onTranscript((transcripts) => {
  const latest = transcripts[0] || "";
  if (latest) {
    heardTextEl.textContent = latest;
  }
  activeGame.onVoice(transcripts);
});

async function toggleCamera(forceStart = false) {
  if (tracker.running && !forceStart) {
    tracker.stopCamera();
    videoPlaceholder.style.display = "flex";
    cameraToggleBtn.textContent = "📷 Start Camera";
    cameraToggleBtn.classList.remove("active");
    updateTrackerUI(tracker.state);
    return false;
  }
  const ok = await tracker.startCamera();
  if (ok) {
    videoPlaceholder.style.display = "none";
    cameraToggleBtn.textContent = "📷 Stop Camera";
    cameraToggleBtn.classList.add("active");
    updateTrackerUI(tracker.state);
  } else {
    trackerStatusBadge.textContent = "Camera Blocked";
  }
  return ok;
}

function toggleMic(forceStart = false) {
  if (voice.active && !forceStart) {
    voice.stop();
    return false;
  }
  return voice.start();
}

async function launchGame({ enableMic }) {
  started = true;
  audio.ensureCtx();
  stageOverlay.classList.add("hidden");
  await toggleCamera(true);
  if (enableMic) {
    toggleMic(true);
  }
  activeGame.start();
}

// Parent controls
startHandsFreeBtn.addEventListener("click", () => launchGame({ enableMic: true }));
startCameraOnlyBtn.addEventListener("click", () => launchGame({ enableMic: false }));
cameraToggleBtn.addEventListener("click", () => toggleCamera(false));
micToggleBtn.addEventListener("click", () => toggleMic(false));

repeatVoiceBtn.addEventListener("click", () => {
  if (currentPrompt) {
    audio.speakBilingual(currentPrompt.speakEn, currentPrompt.speakZh);
  }
});

trackingModeSelect.addEventListener("change", (e) => {
  tracker.setModePreference(e.target.value);
});

languageModeSelect.addEventListener("change", (e) => {
  audio.setLanguageMode(e.target.value);
  voice.setLanguageMode(e.target.value);
});

sensitivitySlider.addEventListener("input", (e) => {
  tracker.setSensitivity(e.target.value);
});

// Game tab switching
document.querySelectorAll(".game-tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".game-tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeGameKey = btn.dataset.game;
    activeGame = games[activeGameKey];
    activeGame.start();
  });
});

// Hidden parent-only keyboard fallback for testing without standing in front of camera
const keyInput = { lane: 0, jump: false, squat: false, handsUp: false, freeze: false };
window.addEventListener("keydown", (e) => {
  if (e.key === "ArrowLeft") keyInput.lane = -1;
  if (e.key === "ArrowRight") keyInput.lane = 1;
  if (e.key === "ArrowUp" || e.key === " ") keyInput.jump = true;
  if (e.key === "ArrowDown") keyInput.squat = true;
  if (e.key === "w" || e.key === "W") keyInput.handsUp = true;
});
window.addEventListener("keyup", (e) => {
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") keyInput.lane = 0;
  if (e.key === "ArrowUp" || e.key === " ") keyInput.jump = false;
  if (e.key === "ArrowDown") keyInput.squat = false;
  if (e.key === "w" || e.key === "W") keyInput.handsUp = false;
});

// Main 60fps Game Loop
let lastTs = performance.now();
function frame(ts) {
  const dt = Math.min(0.05, (ts - lastTs) / 1000);
  lastTs = ts;

  const combinedInput = tracker.running
    ? tracker.state
    : { ...keyInput, energy: keyInput.jump || keyInput.lane !== 0 ? 0.6 : 0, freeze: false };

  boy.update(dt, combinedInput);
  if (started) {
    activeGame.update(dt, boy, combinedInput);
  }
  confetti.update(dt);

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  activeGame.draw(ctx, canvas.width, canvas.height, boy);
  confetti.draw(ctx);

  requestAnimationFrame(frame);
}

// Initial render
activeGame.start();
requestAnimationFrame(frame);

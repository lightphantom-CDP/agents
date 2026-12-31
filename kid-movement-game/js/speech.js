// Bilingual Web Speech API + cheerful Web Audio API sound effects

class BilingualAudio {
  constructor() {
    this.langMode = "both"; // "both" | "en" | "zh"
    this.ctx = null;
    this.lastSpokenAt = 0;
    this.enVoice = null;
    this.zhVoice = null;

    if ("speechSynthesis" in window) {
      const loadVoices = () => {
        const voices = window.speechSynthesis.getVoices();
        this.enVoice =
          voices.find((v) => v.lang.startsWith("en-US") && /samantha|alex|aria|jenny|natural/i.test(v.name)) ||
          voices.find((v) => v.lang.startsWith("en")) ||
          null;
        this.zhVoice =
          voices.find((v) => v.lang.startsWith("zh-CN") && /tingting|xiaoxiao|meijia|natural/i.test(v.name)) ||
          voices.find((v) => v.lang.startsWith("zh")) ||
          null;
      };
      loadVoices();
      window.speechSynthesis.onvoiceschanged = loadVoices;
    }
  }

  setLanguageMode(mode) {
    this.langMode = mode;
  }

  ensureCtx() {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) this.ctx = new AudioCtx();
    }
    if (this.ctx && this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
  }

  playJumpSound() {
    try {
      this.ensureCtx();
      if (!this.ctx) return;
      const now = this.ctx.currentTime;
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(240, now);
      osc.frequency.exponentialRampToValueAtTime(560, now + 0.16);
      gain.gain.setValueAtTime(0.14, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.18);
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.start(now);
      osc.stop(now + 0.19);
    } catch (_) {}
  }

  playCatchSound() {
    try {
      this.ensureCtx();
      if (!this.ctx) return;
      const now = this.ctx.currentTime;
      const notes = [523.25, 659.25, 783.99, 1046.5]; // C5 E5 G5 C6
      notes.forEach((freq, i) => {
        const osc = this.ctx.createOscillator();
        const gain = this.ctx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(freq, now + i * 0.055);
        gain.gain.setValueAtTime(0.14, now + i * 0.055);
        gain.gain.exponentialRampToValueAtTime(0.001, now + i * 0.055 + 0.18);
        osc.connect(gain);
        gain.connect(this.ctx.destination);
        osc.start(now + i * 0.055);
        osc.stop(now + i * 0.055 + 0.2);
      });
    } catch (_) {}
  }

  playPopSound() {
    try {
      this.ensureCtx();
      if (!this.ctx) return;
      const now = this.ctx.currentTime;
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(380, now);
      osc.frequency.exponentialRampToValueAtTime(840, now + 0.08);
      gain.gain.setValueAtTime(0.16, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.1);
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.start(now);
      osc.stop(now + 0.11);
    } catch (_) {}
  }

  speakBilingual(enText, zhText, { interrupt = true, rate = 0.94 } = {}) {
    if (!("speechSynthesis" in window)) return;
    const now = performance.now();
    if (!interrupt && now - this.lastSpokenAt < 900) return;
    this.lastSpokenAt = now;

    if (interrupt) {
      window.speechSynthesis.cancel();
    }

    const queue = [];
    if (this.langMode === "both" || this.langMode === "en") {
      if (enText) {
        const uEn = new SpeechSynthesisUtterance(enText);
        uEn.lang = "en-US";
        if (this.enVoice) uEn.voice = this.enVoice;
        uEn.rate = rate;
        uEn.pitch = 1.12;
        queue.push(uEn);
      }
    }
    if (this.langMode === "both" || this.langMode === "zh") {
      if (zhText) {
        const uZh = new SpeechSynthesisUtterance(zhText);
        uZh.lang = "zh-CN";
        if (this.zhVoice) uZh.voice = this.zhVoice;
        uZh.rate = rate * 0.92;
        uZh.pitch = 1.1;
        queue.push(uZh);
      }
    }

    queue.forEach((utterance) => window.speechSynthesis.speak(utterance));
  }
}

export const audio = new BilingualAudio();

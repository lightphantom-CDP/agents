// Hands-free Bilingual Speech Recognition (English + Mandarin)
// Uses browser SpeechRecognition / webkitSpeechRecognition on localhost.

export class VoiceListener {
  constructor() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    this.supported = Boolean(SR);
    this.SR = SR;
    this.recognition = null;
    this.active = false;
    this.langMode = "both"; // "both" | "en" | "zh"
    this._onTranscript = null;
    this._onStatus = null;
    this._restartTimer = null;
  }

  onTranscript(cb) {
    this._onTranscript = cb;
  }

  onStatus(cb) {
    this._onStatus = cb;
  }

  setLanguageMode(mode) {
    this.langMode = mode;
    if (this.active) {
      this.stop();
      setTimeout(() => this.start(), 150);
    }
  }

  start() {
    if (!this.supported) {
      this._emitStatus("unsupported", "Voice Mic N/A in this browser (use Chrome)");
      return false;
    }
    if (this.active) return true;
    this.active = true;
    this._startSession();
    return true;
  }

  stop() {
    this.active = false;
    clearTimeout(this._restartTimer);
    if (this.recognition) {
      try {
        this.recognition.onend = null;
        this.recognition.stop();
      } catch (_) {}
      this.recognition = null;
    }
    this._emitStatus("off", "Mic Off");
  }

  _startSession() {
    if (!this.active || !this.SR) return;
    const rec = new this.SR();
    // zh-CN in Chrome recognizes Mandarin AND common English words when spoken clearly!
    // When user chooses English Only, use en-US.
    rec.lang = this.langMode === "en" ? "en-US" : "zh-CN";
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 3;

    rec.onstart = () => {
      this._emitStatus("listening", this.langMode === "en" ? "Listening (EN)" : "Listening (中/EN)");
    };

    rec.onresult = (event) => {
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const res = event.results[i];
        const transcripts = [];
        for (let a = 0; a < res.length; a++) {
          transcripts.push(res[a].transcript.trim());
        }
        if (this._onTranscript && transcripts.length > 0) {
          this._onTranscript(transcripts, res.isFinal);
        }
      }
    };

    rec.onerror = (e) => {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") {
        this.active = false;
        this._emitStatus("blocked", "Mic permission denied");
        return;
      }
      // Transient errors ("no-speech", "network") auto-restart smoothly
    };

    rec.onend = () => {
      if (this.active) {
        clearTimeout(this._restartTimer);
        this._restartTimer = setTimeout(() => this._startSession(), 220);
      }
    };

    this.recognition = rec;
    try {
      rec.start();
    } catch (_) {}
  }

  _emitStatus(code, label) {
    if (this._onStatus) this._onStatus(code, label);
  }
}

// Helper to match spoken transcripts against English + Mandarin targets (including Pinyin-like / simple toddler variants)
export function matchesWord(transcripts, target) {
  if (!target || !transcripts?.length) return false;
  const joined = transcripts.join(" ").toLowerCase();
  const candidates = [target.en, target.zh, target.id];
  if (target.pinyin) {
    candidates.push(target.pinyin.replace(/[āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ\s!]/g, ""));
  }
  // Common toddler-friendly aliases
  const aliases = {
    apple: ["苹果", "apple", "ping guo"],
    banana: ["香蕉", "banana", "xiang jiao"],
    orange: ["橙子", "橘子", "orange"],
    grape: ["葡萄", "grape", "grapes"],
    watermelon: ["西瓜", "watermelon"],
    strawberry: ["草莓", "strawberry"],
    dog: ["小狗", "狗", "dog", "puppy", "woof"],
    cat: ["小猫", "猫", "cat", "kitty", "meow"],
    duck: ["鸭子", "鸭", "duck", "quack"],
    frog: ["青蛙", "frog", "ribbit"],
    rabbit: ["兔子", "rabbit", "bunny"],
    fish: ["小鱼", "鱼", "fish"],
    lion: ["狮子", "lion", "roar"],
    panda: ["熊猫", "panda"],
    star: ["星星", "star"],
    sun: ["太阳", "sun"],
    rainbow: ["彩虹", "rainbow"],
    car: ["汽车", "车", "car"],
    red: ["红色", "红", "red"],
    blue: ["蓝色", "蓝", "blue"],
    yellow: ["黄色", "黄", "yellow"],
    green: ["绿色", "绿", "green"],
    jump: ["跳", "跳一跳", "jump"],
    handsUp: ["举手", "举起手", "hands up", "up"],
    squat: ["蹲", "蹲下", "squat", "down"],
    left: ["左", "向左", "left"],
    right: ["右", "向右", "right"],
    freeze: ["不许动", "freeze", "stop"]
  };

  const extra = aliases[target.id] || [];
  return [...candidates, ...extra].some((word) => {
    if (!word) return false;
    const clean = word.toLowerCase().trim();
    return clean.length > 0 && joined.includes(clean);
  });
}

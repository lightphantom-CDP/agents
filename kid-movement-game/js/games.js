import { VOCAB_ITEMS, COLOR_TARGETS, ACTION_PROMPTS, PRAISE_PHRASES } from "./vocab.js";
import { audio } from "./speech.js";
import { matchesWord } from "./voiceInput.js";

const LANE_X = [200, 450, 700];

function pickRandom(arr, excludeId = null) {
  const pool = excludeId ? arr.filter((x) => x.id !== excludeId) : arr;
  return pool[Math.floor(Math.random() * pool.length)];
}

export class ConfettiSystem {
  constructor() {
    this.particles = [];
  }

  burst(x, y, count = 26) {
    const colors = ["#ff6b6b", "#ffd43b", "#51cf66", "#339af0", "#cc5de8", "#ff922b"];
    for (let i = 0; i < count; i++) {
      const angle = Math.random() * Math.PI * 2;
      const speed = 120 + Math.random() * 240;
      this.particles.push({
        x,
        y,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - 90,
        size: 6 + Math.random() * 7,
        color: colors[i % colors.length],
        life: 0.9 + Math.random() * 0.5,
        maxLife: 1.4,
        rot: Math.random() * Math.PI
      });
    }
  }

  update(dt) {
    for (let i = this.particles.length - 1; i >= 0; i--) {
      const p = this.particles[i];
      p.x += p.vx * dt;
      p.y += p.vy * dt;
      p.vy += 420 * dt;
      p.rot += 5 * dt;
      p.life -= dt;
      if (p.life <= 0) this.particles.splice(i, 1);
    }
  }

  draw(ctx) {
    for (const p of this.particles) {
      ctx.save();
      ctx.globalAlpha = Math.max(0, p.life / p.maxLife);
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.fillStyle = p.color;
      ctx.fillRect(-p.size / 2, -p.size / 2, p.size, p.size * 0.65);
      ctx.restore();
    }
  }
}

function drawParkBackground(ctx, w, h, t) {
  // Sky gradient
  const sky = ctx.createLinearGradient(0, 0, 0, h);
  sky.addColorStop(0, "#aee2ff");
  sky.addColorStop(0.68, "#e6f7ff");
  sky.addColorStop(0.69, "#8ce99a");
  sky.addColorStop(1, "#51cf66");
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, w, h);

  // Sun
  ctx.save();
  ctx.fillStyle = "#ffe066";
  ctx.beginPath();
  ctx.arc(800, 78, 42 + Math.sin(t * 2) * 2, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  // Fluffy drifting clouds
  drawCloud(ctx, ((t * 18) % (w + 180)) - 90, 75, 1);
  drawCloud(ctx, ((t * 12 + 420) % (w + 180)) - 90, 120, 0.8);

  // Soft hills
  ctx.fillStyle = "#69db7c";
  ctx.beginPath();
  ctx.moveTo(0, h * 0.72);
  ctx.quadraticCurveTo(w * 0.25, h * 0.61, w * 0.52, h * 0.72);
  ctx.quadraticCurveTo(w * 0.78, h * 0.82, w, h * 0.69);
  ctx.lineTo(w, h);
  ctx.lineTo(0, h);
  ctx.closePath();
  ctx.fill();

  // 3 soft stepping-stone lanes on grass
  ctx.fillStyle = "rgba(255, 255, 255, 0.35)";
  for (const lx of LANE_X) {
    ctx.beginPath();
    ctx.ellipse(lx, 462, 72, 18, 0, 0, Math.PI * 2);
    ctx.fill();
  }
}

function drawCloud(ctx, x, y, s) {
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(s, s);
  ctx.fillStyle = "rgba(255, 255, 255, 0.9)";
  ctx.beginPath();
  ctx.arc(0, 0, 26, 0, Math.PI * 2);
  ctx.arc(28, -8, 30, 0, Math.PI * 2);
  ctx.arc(58, 0, 24, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

// ======================================================
// GAME 1: Catch & Jump (跳一跳抓单词)
// ======================================================
export class CatchJumpGame {
  constructor(callbacks) {
    this.cb = callbacks;
    this.time = 0;
    this.item = null;
    this.cooldown = 0;
    this.magnetized = false;
    this.floatingText = null;
  }

  start() {
    this.spawnItem();
  }

  spawnItem() {
    const prevId = this.item?.vocab?.id;
    const vocab = pickRandom(VOCAB_ITEMS, prevId);
    const laneIdx = Math.floor(Math.random() * 3);
    const isHigh = Math.random() < 0.38; // encourage jumping!
    this.item = {
      vocab,
      laneIdx,
      x: LANE_X[laneIdx],
      y: -45,
      targetY: isHigh ? 250 : 355,
      speed: 85, // gentle speed for 3yo
      isHigh,
      bobPhase: Math.random() * Math.PI * 2
    };
    this.magnetized = false;
    this.cb.onPrompt({
      emoji: vocab.emoji,
      en: isHigh ? `Jump for ${vocab.en}!` : `Catch ${vocab.en}!`,
      zh: isHigh ? `跳起来抓${vocab.zh}！` : `抓${vocab.zh}！`,
      pinyin: vocab.pinyin,
      speakEn: vocab.en,
      speakZh: vocab.zh
    });
  }

  onVoice(transcripts) {
    if (!this.item || this.magnetized) return false;
    if (matchesWord(transcripts, this.item.vocab)) {
      this.magnetized = true;
      this.floatingText = { text: "🎙️ Voice Magic! +2 ⭐", x: this.item.x, y: this.item.y, life: 1.2 };
      this.cb.onVoiceMatched(`${this.item.vocab.en} / ${this.item.vocab.zh}`);
      return true;
    }
    return false;
  }

  update(dt, boy, input) {
    this.time += dt;
    // Move boy to tracked lane (-1 -> 0, 0 -> 1, 1 -> 2)
    const laneIndex = (input.lane ?? 0) + 1;
    boy.targetX = LANE_X[laneIndex];

    if (input.jump && boy.yOffset === 0) {
      boy.triggerJump();
      audio.playJumpSound();
    }

    if (this.floatingText) {
      this.floatingText.y -= 40 * dt;
      this.floatingText.life -= dt;
      if (this.floatingText.life <= 0) this.floatingText = null;
    }

    if (this.cooldown > 0) {
      this.cooldown -= dt;
      if (this.cooldown <= 0) this.spawnItem();
      return;
    }

    if (!this.item) return;

    if (this.magnetized) {
      // Fly smoothly to boy!
      this.item.x += (boy.x - this.item.x) * Math.min(1, dt * 10);
      this.item.y += (boy.groundY + boy.yOffset - 80 - this.item.y) * Math.min(1, dt * 10);
    } else {
      if (this.item.y < this.item.targetY) {
        this.item.y += this.item.speed * dt;
      } else {
        // Hover gently waiting for the child! No unfair timeout.
        this.item.y = this.item.targetY + Math.sin(this.time * 3 + this.item.bobPhase) * 12;
      }
    }

    // Check catch collision with boy
    const boyCenterY = boy.groundY + boy.yOffset - 75;
    const dist = Math.hypot(this.item.x - boy.x, this.item.y - boyCenterY);
    if (dist < 78) {
      const vocab = this.item.vocab;
      const bonus = this.magnetized ? 2 : 1;
      const praise = pickRandom(PRAISE_PHRASES);
      audio.playCatchSound();
      audio.speakBilingual(`${vocab.en}! ${praise.en}`, `${vocab.zh}！${praise.zh}`);
      boy.triggerCelebrate(1.1);
      this.cb.onReward(vocab, bonus, this.item.x, this.item.y);
      this.item = null;
      this.cooldown = 1.25;
    }
  }

  draw(ctx, w, h, boy) {
    drawParkBackground(ctx, w, h, this.time);

    if (this.item) {
      const it = this.item;
      // Draw glowing target circle on ground lane so 3yo sees where to stand
      ctx.save();
      ctx.strokeStyle = it.vocab.color;
      ctx.lineWidth = 4;
      ctx.setLineDash([8, 6]);
      ctx.beginPath();
      ctx.ellipse(it.x, 462, 62, 16, 0, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();

      // Draw bubble
      ctx.save();
      ctx.fillStyle = "rgba(255, 255, 255, 0.92)";
      ctx.strokeStyle = it.vocab.color;
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.arc(it.x, it.y, 48, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();

      ctx.font = "50px sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(it.vocab.emoji, it.x, it.y - 4);

      // Word pill under bubble
      ctx.fillStyle = "#1f2a44";
      ctx.font = "bold 18px Nunito, sans-serif";
      ctx.fillText(`${it.vocab.en} • ${it.vocab.zh}`, it.x, it.y + 66);

      if (it.isHigh) {
        ctx.fillStyle = "#d9480f";
        ctx.font = "bold 15px Nunito, sans-serif";
        ctx.fillText("⬆️ JUMP! 跳!", it.x, it.y - 62);
      }
      ctx.restore();
    }

    boy.draw(ctx);

    if (this.floatingText) {
      ctx.save();
      ctx.fillStyle = "#2b8a3e";
      ctx.font = "bold 24px Nunito, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(this.floatingText.text, this.floatingText.x, this.floatingText.y);
      ctx.restore();
    }
  }
}

// ======================================================
// GAME 2: Leo Says Move! (跟我动一动)
// ======================================================
export class SimonSaysGame {
  constructor(callbacks) {
    this.cb = callbacks;
    this.time = 0;
    this.action = null;
    this.progress = 0; // 0..1
    this.cooldown = 0;
    this.voiceBoost = false;
  }

  start() {
    this.nextAction();
  }

  nextAction() {
    const prevId = this.action?.id;
    this.action = pickRandom(ACTION_PROMPTS, prevId);
    this.progress = 0;
    this.voiceBoost = false;
    this.cb.onPrompt({
      emoji: this.action.emoji,
      en: this.action.en,
      zh: this.action.zh,
      pinyin: this.action.pinyin,
      speakEn: this.action.en,
      speakZh: this.action.zh
    });
  }

  onVoice(transcripts) {
    if (!this.action || this.cooldown > 0) return false;
    if (matchesWord(transcripts, this.action)) {
      this.progress = Math.min(1, this.progress + 0.65);
      this.voiceBoost = true;
      this.cb.onVoiceMatched(`${this.action.en} / ${this.action.zh}`);
      return true;
    }
    return false;
  }

  update(dt, boy, input) {
    this.time += dt;
    const laneIndex = (input.lane ?? 0) + 1;
    boy.targetX = LANE_X[laneIndex];

    if (input.jump && boy.yOffset === 0) {
      boy.triggerJump();
      audio.playJumpSound();
    }

    if (this.cooldown > 0) {
      this.cooldown -= dt;
      if (this.cooldown <= 0) this.nextAction();
      return;
    }

    if (!this.action) return;

    let matching = false;
    switch (this.action.pose) {
      case "jump":
        matching = input.jump || boy.yOffset < -10 || input.energy > 0.55;
        break;
      case "handsUp":
        matching = input.handsUp;
        break;
      case "squat":
        matching = input.squat;
        break;
      case "left":
        matching = input.lane === -1;
        break;
      case "right":
        matching = input.lane === 1;
        break;
      case "freeze":
        matching = input.freeze || input.energy < 0.08;
        break;
    }

    if (matching) {
      this.progress += dt * (this.action.pose === "jump" ? 1.5 : 0.85);
    } else {
      this.progress = Math.max(0, this.progress - dt * 0.15);
    }

    if (this.progress >= 1) {
      const completed = this.action;
      const praise = pickRandom(PRAISE_PHRASES);
      audio.playCatchSound();
      audio.speakBilingual(`${praise.en}`, `${praise.zh}`);
      boy.triggerCelebrate(1.2);
      this.cb.onReward(
        { id: completed.id, emoji: completed.emoji, en: completed.en, zh: completed.zh },
        this.voiceBoost ? 2 : 1,
        boy.x,
        boy.groundY - 120
      );
      this.cooldown = 1.4;
    }
  }

  draw(ctx, w, h, boy) {
    drawParkBackground(ctx, w, h, this.time);

    if (this.action) {
      // Big Rainbow Progress Ring at top center
      const cx = w / 2;
      const cy = 155;
      const radius = 82;

      ctx.save();
      ctx.fillStyle = "rgba(255, 255, 255, 0.92)";
      ctx.beginPath();
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.fill();

      // Track ring
      ctx.strokeStyle = "#e9ecef";
      ctx.lineWidth = 14;
      ctx.beginPath();
      ctx.arc(cx, cy, radius - 4, 0, Math.PI * 2);
      ctx.stroke();

      // Active green/gold progress arc
      if (this.progress > 0) {
        ctx.strokeStyle = this.progress > 0.7 ? "#40c057" : "#ffd43b";
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.arc(cx, cy, radius - 4, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.min(1, this.progress));
        ctx.stroke();
      }

      ctx.font = "64px sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(this.action.emoji, cx, cy - 6);

      ctx.fillStyle = "#1f2a44";
      ctx.font = "bold 20px Nunito, sans-serif";
      ctx.fillText(this.action.tip, cx, cy + 108);
      ctx.restore();
    }

    boy.draw(ctx);
  }
}

// ======================================================
// GAME 3: Speak & Pop Colors (颜色动物派对)
// ======================================================
export class ColorPartyGame {
  constructor(callbacks) {
    this.cb = callbacks;
    this.time = 0;
    this.bubbles = [];
    this.target = null;
    this.cooldown = 0;
  }

  start() {
    this.setupRound();
  }

  setupRound() {
    // Pick 3 distinct colors for Left, Center, Right zones
    const shuffled = [...COLOR_TARGETS].sort(() => Math.random() - 0.5).slice(0, 3);
    this.bubbles = shuffled.map((colorObj, idx) => ({
      colorObj,
      x: LANE_X[idx],
      y: 190 + (idx === 1 ? -20 : 10),
      laneIdx: idx,
      popped: false,
      scale: 1
    }));
    const prevId = this.target?.id;
    const targetChoices = shuffled.filter((c) => c.id !== prevId);
    this.target = targetChoices[Math.floor(Math.random() * targetChoices.length)] || shuffled[0];

    this.cb.onPrompt({
      emoji: this.target.emoji,
      en: `Find ${this.target.en}!`,
      zh: `找${this.target.zh}！`,
      pinyin: this.target.pinyin,
      speakEn: `${this.target.en}!`,
      speakZh: `${this.target.zh}！`
    });
  }

  onVoice(transcripts) {
    if (!this.target || this.cooldown > 0) return false;
    if (matchesWord(transcripts, this.target)) {
      const b = this.bubbles.find((item) => item.colorObj.id === this.target.id);
      if (b) this._popBubble(b, true);
      this.cb.onVoiceMatched(`${this.target.en} / ${this.target.zh}`);
      return true;
    }
    return false;
  }

  _popBubble(bubble, viaVoice = false) {
    if (bubble.popped) return;
    bubble.popped = true;
    const praise = pickRandom(PRAISE_PHRASES);
    audio.playPopSound();
    setTimeout(() => audio.playCatchSound(), 90);
    audio.speakBilingual(
      `${this.target.en}! ${praise.en}`,
      `${this.target.zh}！${praise.zh}`
    );
    this.cb.onReward(
      { id: this.target.id, emoji: this.target.emoji, en: this.target.en, zh: this.target.zh },
      viaVoice ? 2 : 1,
      bubble.x,
      bubble.y
    );
    this.cooldown = 1.4;
  }

  update(dt, boy, input) {
    this.time += dt;
    const laneIndex = (input.lane ?? 0) + 1;
    boy.targetX = LANE_X[laneIndex];

    if (input.jump && boy.yOffset === 0) {
      boy.triggerJump();
      audio.playJumpSound();
    }

    if (this.cooldown > 0) {
      this.cooldown -= dt;
      if (this.cooldown <= 0) this.setupRound();
      return;
    }

    // Pop target bubble if boy stands in matching lane AND jumps or raises hands (or moves energetically)
    const targetBubble = this.bubbles.find((b) => b.colorObj.id === this.target?.id);
    if (targetBubble && !targetBubble.popped) {
      const inSameLane = laneIndex === targetBubble.laneIdx;
      const activeAction = input.jump || input.handsUp || boy.yOffset < -12 || input.energy > 0.35;
      if (inSameLane && activeAction) {
        boy.triggerCelebrate(1.1);
        this._popBubble(targetBubble, false);
      }
    }
  }

  draw(ctx, w, h, boy) {
    drawParkBackground(ctx, w, h, this.time);

    for (const b of this.bubbles) {
      if (b.popped) continue;
      const bobY = b.y + Math.sin(this.time * 3 + b.laneIdx) * 10;
      const isTarget = b.colorObj.id === this.target?.id;

      ctx.save();
      // Glow behind target color
      if (isTarget) {
        ctx.fillStyle = "rgba(255, 255, 255, 0.55)";
        ctx.beginPath();
        ctx.arc(b.x, bobY, 74 + Math.sin(this.time * 6) * 5, 0, Math.PI * 2);
        ctx.fill();
      }

      // Colorful balloon
      ctx.fillStyle = b.colorObj.hex;
      ctx.beginPath();
      ctx.arc(b.x, bobY, 60, 0, Math.PI * 2);
      ctx.fill();

      // Highlight
      ctx.fillStyle = "rgba(255, 255, 255, 0.3)";
      ctx.beginPath();
      ctx.ellipse(b.x - 18, bobY - 22, 16, 9, -0.5, 0, Math.PI * 2);
      ctx.fill();

      ctx.font = "44px sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(b.colorObj.animal, b.x, bobY);

      ctx.fillStyle = "#1f2a44";
      ctx.font = "bold 20px Nunito, sans-serif";
      ctx.fillText(`${b.colorObj.en} ${b.colorObj.zh}`, b.x, bobY + 86);
      ctx.restore();
    }

    boy.draw(ctx);
  }
}

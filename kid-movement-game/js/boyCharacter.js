// Animated cute Boy character rendered on HTML5 Canvas
// Supports idle, run, jump, squat, handsUp, wave, freeze, celebrate states

export class BoyCharacter {
  constructor() {
    this.x = 450;
    this.targetX = 450;
    this.groundY = 445;
    this.yOffset = 0;
    this.vy = 0;
    this.scale = 1.05;
    this.state = "idle";
    this.stateTimer = 0;
    this.animTime = 0;
    this.facing = 1; // 1 right, -1 left
    this.celebrateTimer = 0;
    this.blinkTimer = 0;
  }

  triggerJump() {
    if (this.yOffset === 0) {
      this.vy = -15.5;
      this.state = "jump";
      this.stateTimer = 0.55;
    }
  }

  triggerCelebrate(duration = 1.1) {
    this.celebrateTimer = duration;
  }

  update(dt, input) {
    this.animTime += dt;
    this.blinkTimer += dt;
    if (this.celebrateTimer > 0) this.celebrateTimer = Math.max(0, this.celebrateTimer - dt);
    if (this.stateTimer > 0) this.stateTimer = Math.max(0, this.stateTimer - dt);

    // Smooth horizontal movement toward lane/target
    const dx = this.targetX - this.x;
    this.x += dx * Math.min(1, dt * 11);
    if (Math.abs(dx) > 4) {
      this.facing = dx > 0 ? 1 : -1;
    }

    // Jump physics
    if (this.yOffset < 0 || this.vy < 0) {
      this.yOffset += this.vy * (dt * 60);
      this.vy += 0.72 * (dt * 60);
      if (this.yOffset >= 0) {
        this.yOffset = 0;
        this.vy = 0;
      }
    }

    // Determine pose state
    if (this.celebrateTimer > 0) {
      this.state = "celebrate";
    } else if (this.yOffset < -6) {
      this.state = "jump";
    } else if (input?.squat) {
      this.state = "squat";
    } else if (input?.handsUp) {
      this.state = "handsUp";
    } else if (input?.freeze) {
      this.state = "freeze";
    } else if (Math.abs(dx) > 10 || (input && input.energy > 0.25)) {
      this.state = "run";
    } else {
      this.state = "idle";
    }
  }

  draw(ctx) {
    const t = this.animTime;
    const isSquat = this.state === "squat";
    const isJump = this.state === "jump";
    const isHandsUp = this.state === "handsUp";
    const isCelebrate = this.state === "celebrate";
    const isRun = this.state === "run";
    const isFreeze = this.state === "freeze";

    // Shadow on ground
    const shadowScale = Math.max(0.45, 1 + this.yOffset / 220);
    ctx.save();
    ctx.fillStyle = "rgba(31, 42, 68, 0.16)";
    ctx.beginPath();
    ctx.ellipse(this.x, this.groundY + 12, 42 * shadowScale, 11 * shadowScale, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    // Character root transform
    const bob = isRun ? Math.abs(Math.sin(t * 11)) * -6 : isCelebrate ? Math.abs(Math.sin(t * 10)) * -14 : Math.sin(t * 3) * 2.5;
    const squatDrop = isSquat ? 28 : 0;

    ctx.save();
    ctx.translate(this.x, this.groundY + this.yOffset + bob + squatDrop);
    ctx.scale(this.scale, this.scale);

    // Limb angles
    let leftArmAngle = 0.25 + Math.sin(t * 3) * 0.06;
    let rightArmAngle = -0.25 - Math.sin(t * 3) * 0.06;
    let leftLegAngle = 0;
    let rightLegAngle = 0;

    if (isRun) {
      leftArmAngle = Math.sin(t * 11) * 0.7;
      rightArmAngle = -Math.sin(t * 11) * 0.7;
      leftLegAngle = -Math.sin(t * 11) * 0.55;
      rightLegAngle = Math.sin(t * 11) * 0.55;
    } else if (isJump) {
      leftArmAngle = 2.4;
      rightArmAngle = -2.4;
      leftLegAngle = -0.35;
      rightLegAngle = 0.35;
    } else if (isHandsUp) {
      leftArmAngle = 2.75 + Math.sin(t * 8) * 0.12;
      rightArmAngle = -2.75 - Math.sin(t * 8) * 0.12;
    } else if (isCelebrate) {
      leftArmAngle = 2.5 + Math.sin(t * 14) * 0.45;
      rightArmAngle = -2.5 - Math.sin(t * 14) * 0.45;
      leftLegAngle = Math.sin(t * 10) * 0.25;
      rightLegAngle = -Math.sin(t * 10) * 0.25;
    } else if (isSquat) {
      leftArmAngle = 0.85;
      rightArmAngle = -0.85;
      leftLegAngle = 0.45;
      rightLegAngle = -0.45;
    } else if (isFreeze) {
      leftArmAngle = 0.15;
      rightArmAngle = -0.15;
    }

    // Legs & Sneakers
    this._drawLeg(ctx, -15, -36, leftLegAngle, isSquat);
    this._drawLeg(ctx, 15, -36, rightLegAngle, isSquat);

    // Torso (Bright Orange T-shirt with Star!)
    ctx.save();
    ctx.fillStyle = "#ff7a2f";
    this._roundRect(ctx, -26, -86, 52, 54, 18);
    ctx.fill();
    // Shirt collar
    ctx.fillStyle = "#ffd43b";
    ctx.beginPath();
    ctx.arc(0, -84, 12, 0, Math.PI);
    ctx.fill();
    // Star badge on shirt
    this._drawStar(ctx, 0, -58, 11, "#ffd43b");
    ctx.restore();

    // Arms
    this._drawArm(ctx, -26, -76, leftArmAngle);
    this._drawArm(ctx, 26, -76, rightArmAngle);

    // Head
    ctx.save();
    ctx.translate(0, -112);

    // Ears
    ctx.fillStyle = "#ffcfb3";
    ctx.beginPath();
    ctx.arc(-28, 2, 7, 0, Math.PI * 2);
    ctx.arc(28, 2, 7, 0, Math.PI * 2);
    ctx.fill();

    // Face circle
    ctx.fillStyle = "#ffd9c0";
    ctx.beginPath();
    ctx.arc(0, 0, 29, 0, Math.PI * 2);
    ctx.fill();

    // Rosy cheeks
    ctx.fillStyle = "rgba(255, 107, 107, 0.35)";
    ctx.beginPath();
    ctx.ellipse(-16, 8, 6, 4, 0, 0, Math.PI * 2);
    ctx.ellipse(16, 8, 6, 4, 0, 0, Math.PI * 2);
    ctx.fill();

    // Eyes (blink every ~3.5s)
    const isBlinking = (this.blinkTimer % 3.6) > 3.45;
    ctx.fillStyle = "#1f2a44";
    if (isBlinking) {
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = "#1f2a44";
      ctx.beginPath();
      ctx.moveTo(-14, -2);
      ctx.lineTo(-6, -2);
      ctx.moveTo(6, -2);
      ctx.lineTo(14, -2);
      ctx.stroke();
    } else {
      ctx.beginPath();
      ctx.arc(-10, -3, 4.2, 0, Math.PI * 2);
      ctx.arc(10, -3, 4.2, 0, Math.PI * 2);
      ctx.fill();
      // Eye sparkle
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(-11.2, -4.5, 1.6, 0, Math.PI * 2);
      ctx.arc(8.8, -4.5, 1.6, 0, Math.PI * 2);
      ctx.fill();
    }

    // Mouth (big happy smile or excited O when jumping/celebrating)
    ctx.strokeStyle = "#c92a2a";
    ctx.fillStyle = "#ff6b6b";
    ctx.lineWidth = 2.5;
    if (isCelebrate || isJump) {
      ctx.beginPath();
      ctx.arc(0, 9, 7, 0, Math.PI);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    } else if (isFreeze) {
      ctx.beginPath();
      ctx.arc(0, 10, 3.5, 0, Math.PI * 2);
      ctx.stroke();
    } else {
      ctx.beginPath();
      ctx.arc(0, 7, 9, 0.15, Math.PI - 0.15);
      ctx.stroke();
    }

    // Hair tuft + Cool Blue Baseball Cap
    ctx.fillStyle = "#3b2f2f";
    ctx.beginPath();
    ctx.arc(-18, -14, 9, 0, Math.PI * 2);
    ctx.arc(18, -14, 9, 0, Math.PI * 2);
    ctx.fill();

    // Cap dome
    ctx.fillStyle = "#2f9bff";
    ctx.beginPath();
    ctx.arc(0, -14, 30, Math.PI, 0);
    ctx.closePath();
    ctx.fill();

    // Cap stripe + brim
    ctx.fillStyle = "#ffd43b";
    ctx.fillRect(-5, -42, 10, 22);
    ctx.fillStyle = "#1c7ed6";
    ctx.beginPath();
    ctx.ellipse(12 * this.facing, -14, 24, 6.5, 0, 0, Math.PI * 2);
    ctx.fill();

    ctx.restore(); // end head
    ctx.restore(); // end character
  }

  _drawArm(ctx, ox, oy, angle) {
    ctx.save();
    ctx.translate(ox, oy);
    ctx.rotate(angle);
    // Sleeve
    ctx.fillStyle = "#ff7a2f";
    this._roundRect(ctx, -7, -4, 14, 16, 7);
    ctx.fill();
    // Arm skin
    ctx.fillStyle = "#ffd9c0";
    this._roundRect(ctx, -5.5, 8, 11, 24, 5.5);
    ctx.fill();
    // Hand
    ctx.beginPath();
    ctx.arc(0, 34, 7, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  _drawLeg(ctx, ox, oy, angle, isSquat) {
    ctx.save();
    ctx.translate(ox, oy);
    ctx.rotate(angle);
    const legLen = isSquat ? 18 : 28;
    // Shorts/pants
    ctx.fillStyle = "#364fc7";
    this._roundRect(ctx, -9, -4, 18, legLen, 7);
    ctx.fill();
    // Sneaker
    ctx.fillStyle = "#fa5252";
    this._roundRect(ctx, -10, legLen - 4, 24, 12, 6);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(-8, legLen + 5, 20, 3);
    ctx.restore();
  }

  _roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  _drawStar(ctx, cx, cy, r, color) {
    ctx.save();
    ctx.fillStyle = color;
    ctx.beginPath();
    for (let i = 0; i < 5; i++) {
      const a1 = (i * 2 * Math.PI) / 5 - Math.PI / 2;
      const a2 = a1 + Math.PI / 5;
      ctx.lineTo(cx + Math.cos(a1) * r, cy + Math.sin(a1) * r);
      ctx.lineTo(cx + Math.cos(a2) * (r * 0.45), cy + Math.sin(a2) * (r * 0.45));
    }
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
}

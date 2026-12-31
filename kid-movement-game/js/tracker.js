// Body Movement Tracker:
// 1) AI Pose Tracking via MediaPipe PoseLandmarker (33 body keypoints in-browser)
// 2) Built-in Offline Camera Motion-Zone Tracking (pixel-diff + center of motion)
// Designed specifically for a 3-year-old boy moving naturally in front of a webcam.

export class MovementTracker {
  constructor(videoEl, overlayCanvas) {
    this.video = videoEl;
    this.overlay = overlayCanvas;
    this.ctx = overlayCanvas.getContext("2d");

    // Offscreen low-res canvas for fast pixel-motion tracking
    this.motionCanvas = document.createElement("canvas");
    this.motionCanvas.width = 96;
    this.motionCanvas.height = 72;
    this.motionCtx = this.motionCanvas.getContext("2d", { willReadFrequently: true });
    this.prevFrame = null;

    this.stream = null;
    this.running = false;
    this.modePreference = "auto"; // "auto" | "pose" | "motion"
    this.activeMode = "off"; // "pose" | "motion" | "off"
    this.sensitivity = 7; // 1..10

    this.poseLandmarker = null;
    this.poseLoading = false;
    this.lastVideoTime = -1;

    // Baseline calibration for jump/squat detection
    this.baselineHipY = null;
    this.baselineNoseY = null;
    this.lastJumpAt = 0;
    this.jumpHoldUntil = 0;

    // Output state consumed by games & boy avatar
    this.state = {
      cameraActive: false,
      activeMode: "off",
      lane: 0, // -1 (left), 0 (center), 1 (right)
      smoothX: 0.5, // 0..1 mirrored screen space
      jump: false,
      squat: false,
      handsUp: false,
      freeze: false,
      energy: 0, // 0..1
      landmarks: null
    };

    this._onUpdate = null;
  }

  onUpdate(cb) {
    this._onUpdate = cb;
  }

  setModePreference(pref) {
    this.modePreference = pref;
    if (this.running && (pref === "auto" || pref === "pose") && !this.poseLandmarker && !this.poseLoading) {
      this._initPoseLandmarker();
    }
  }

  setSensitivity(val) {
    this.sensitivity = Number(val) || 7;
  }

  async startCamera() {
    if (this.running) return true;
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" },
        audio: false
      });
      this.video.srcObject = this.stream;
      await this.video.play();

      this.running = true;
      this.state.cameraActive = true;
      this.prevFrame = null;
      this.baselineHipY = null;
      this.baselineNoseY = null;

      if (this.modePreference === "auto" || this.modePreference === "pose") {
        this._initPoseLandmarker();
      }
      this._loop();
      return true;
    } catch (err) {
      console.error("Camera error:", err);
      this.state.cameraActive = false;
      this.activeMode = "error";
      return false;
    }
  }

  stopCamera() {
    this.running = false;
    this.state.cameraActive = false;
    this.activeMode = "off";
    this.state.activeMode = "off";
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    this.video.srcObject = null;
    this.ctx.clearRect(0, 0, this.overlay.width, this.overlay.height);
  }

  async _initPoseLandmarker() {
    if (this.poseLandmarker || this.poseLoading) return;
    this.poseLoading = true;
    try {
      const vision = await import("https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs");
      const { PoseLandmarker, FilesetResolver } = vision;
      const fileset = await FilesetResolver.forVisionTasks(
        "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm"
      );
      this.poseLandmarker = await PoseLandmarker.createFromOptions(fileset, {
        baseOptions: {
          modelAssetPath:
            "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
          delegate: "GPU"
        },
        runningMode: "VIDEO",
        numPoses: 1,
        minPoseDetectionConfidence: 0.45,
        minPosePresenceConfidence: 0.45,
        minTrackingConfidence: 0.45
      });
    } catch (err) {
      console.warn("MediaPipe Pose unavailable (using offline Motion Zones):", err);
      this.poseLandmarker = null;
    } finally {
      this.poseLoading = false;
    }
  }

  _loop() {
    if (!this.running) return;
    if (this.video.readyState >= 2) {
      const wantPose =
        (this.modePreference === "auto" || this.modePreference === "pose") &&
        this.poseLandmarker !== null;

      if (wantPose) {
        this._processPose();
      } else {
        this._processMotionZones();
      }

      if (this._onUpdate) this._onUpdate(this.state);
    }
    requestAnimationFrame(() => this._loop());
  }

  _processPose() {
    this.activeMode = "pose";
    this.state.activeMode = "pose";
    const now = performance.now();
    if (this.video.currentTime === this.lastVideoTime) return;
    this.lastVideoTime = this.video.currentTime;

    const result = this.poseLandmarker.detectForVideo(this.video, now);
    const w = this.overlay.width;
    const h = this.overlay.height;
    this.ctx.clearRect(0, 0, w, h);

    const landmarks = result?.landmarks?.[0];
    if (!landmarks) {
      // Fallback briefly to motion zones if pose momentarily lost (common when 3yo runs fast)
      this._processMotionZones(true);
      return;
    }

    this.state.landmarks = landmarks;

    // Keypoints: 0=nose, 11=L_shoulder, 12=R_shoulder, 15=L_wrist, 16=R_wrist, 23=L_hip, 24=R_hip
    const nose = landmarks[0];
    const lShoulder = landmarks[11];
    const rShoulder = landmarks[12];
    const lWrist = landmarks[15];
    const rWrist = landmarks[16];
    const lHip = landmarks[23];
    const rHip = landmarks[24];

    const centerXRaw = (lShoulder.x + rShoulder.x + lHip.x + rHip.x) / 4;
    // Mirror X because video element is mirrored via CSS scaleX(-1)
    const mirroredX = 1 - centerXRaw;
    this.state.smoothX = this.state.smoothX * 0.65 + mirroredX * 0.35;

    if (this.state.smoothX < 0.37) this.state.lane = -1;
    else if (this.state.smoothX > 0.63) this.state.lane = 1;
    else this.state.lane = 0;

    const shoulderY = (lShoulder.y + rShoulder.y) / 2;
    const hipY = (lHip.y + rHip.y) / 2;
    const bodyHeight = Math.max(0.15, Math.abs(hipY - nose.y));

    // Adaptive baseline standing height (slowly adapts when not jumping/squatting)
    if (this.baselineHipY === null) {
      this.baselineHipY = hipY;
      this.baselineNoseY = nose.y;
    }

    const sensFactor = 1.35 - this.sensitivity * 0.08; // higher sensitivity = smaller threshold
    const jumpThreshold = bodyHeight * 0.17 * sensFactor;
    const squatThreshold = bodyHeight * 0.22 * sensFactor;

    const noseDelta = this.baselineNoseY - nose.y; // positive = moved UP
    const hipDelta = this.baselineHipY - hipY; // positive = moved UP

    const detectedJump = noseDelta > jumpThreshold || hipDelta > jumpThreshold;
    const detectedSquat = nose.y - this.baselineNoseY > squatThreshold;

    if (detectedJump && now - this.lastJumpAt > 420) {
      this.lastJumpAt = now;
      this.jumpHoldUntil = now + 380;
    }
    this.state.jump = now < this.jumpHoldUntil;
    this.state.squat = !this.state.jump && detectedSquat;

    // Slowly calibrate baseline when standing calmly
    if (!detectedJump && !detectedSquat) {
      this.baselineHipY = this.baselineHipY * 0.96 + hipY * 0.04;
      this.baselineNoseY = this.baselineNoseY * 0.96 + nose.y * 0.04;
    }

    // Hands up: either or both wrists raised above shoulder / nose
    const lHandUp = lWrist && lWrist.visibility > 0.35 && lWrist.y < shoulderY - 0.04;
    const rHandUp = rWrist && rWrist.visibility > 0.35 && rWrist.y < shoulderY - 0.04;
    this.state.handsUp = Boolean((lHandUp && rHandUp) || (lWrist.y < nose.y && rWrist.y < nose.y));

    // Also compute pixel motion energy for freeze / dance detection
    const motionEnergy = this._sampleMotionEnergy();
    this.state.energy = motionEnergy;
    this.state.freeze = motionEnergy < 0.05;

    // Draw friendly glowing skeleton on mirror preview
    this._drawPoseOverlay(landmarks, w, h);
  }

  _processMotionZones(isTempFallback = false) {
    if (!isTempFallback) {
      this.activeMode = "motion";
      this.state.activeMode = "motion";
    }
    const mw = this.motionCanvas.width;
    const mh = this.motionCanvas.height;
    this.motionCtx.drawImage(this.video, 0, 0, mw, mh);
    const frame = this.motionCtx.getImageData(0, 0, mw, mh).data;

    if (!this.prevFrame) {
      this.prevFrame = new Uint8ClampedArray(frame);
      return;
    }

    const diffThresh = Math.max(16, 44 - this.sensitivity * 2.5);
    let leftMotion = 0;
    let centerMotion = 0;
    let rightMotion = 0;
    let topMotion = 0;
    let bottomMotion = 0;
    let totalMotion = 0;
    let weightedX = 0;

    for (let y = 0; y < mh; y += 2) {
      for (let x = 0; x < mw; x += 2) {
        const idx = (y * mw + x) * 4;
        const d =
          Math.abs(frame[idx] - this.prevFrame[idx]) +
          Math.abs(frame[idx + 1] - this.prevFrame[idx + 1]) +
          Math.abs(frame[idx + 2] - this.prevFrame[idx + 2]);
        if (d > diffThresh * 2.2) {
          totalMotion++;
          // Mirrored X for display alignment
          const mx = mw - 1 - x;
          weightedX += mx / mw;
          if (mx < mw * 0.35) leftMotion++;
          else if (mx > mw * 0.65) rightMotion++;
          else centerMotion++;

          if (y < mh * 0.3) topMotion++;
          if (y > mh * 0.65) bottomMotion++;
        }
      }
    }

    this.prevFrame.set(frame);

    const sampleCount = (mw / 2) * (mh / 2);
    const energy = Math.min(1, totalMotion / (sampleCount * 0.22));
    this.state.energy = this.state.energy * 0.55 + energy * 0.45;
    this.state.freeze = this.state.energy < 0.05;

    if (totalMotion > 18) {
      const avgX = weightedX / totalMotion;
      this.state.smoothX = this.state.smoothX * 0.7 + avgX * 0.3;
      if (this.state.smoothX < 0.37) this.state.lane = -1;
      else if (this.state.smoothX > 0.63) this.state.lane = 1;
      else this.state.lane = 0;
    }

    const now = performance.now();
    const topRatio = topMotion / Math.max(1, totalMotion);
    if (topMotion > 28 && topRatio > 0.32 && now - this.lastJumpAt > 500) {
      this.lastJumpAt = now;
      this.jumpHoldUntil = now + 380;
    }
    this.state.jump = now < this.jumpHoldUntil;
    this.state.handsUp = topMotion > 35 && topRatio > 0.42;
    this.state.squat = !this.state.jump && bottomMotion > 35 && bottomMotion / Math.max(1, totalMotion) > 0.45;

    if (!isTempFallback) {
      this._drawZoneOverlay(leftMotion, centerMotion, rightMotion, topMotion);
    }
  }

  _sampleMotionEnergy() {
    const mw = this.motionCanvas.width;
    const mh = this.motionCanvas.height;
    this.motionCtx.drawImage(this.video, 0, 0, mw, mh);
    const frame = this.motionCtx.getImageData(0, 0, mw, mh).data;
    if (!this.prevFrame) {
      this.prevFrame = new Uint8ClampedArray(frame);
      return 0;
    }
    let changed = 0;
    for (let i = 0; i < frame.length; i += 16) {
      const d =
        Math.abs(frame[i] - this.prevFrame[i]) +
        Math.abs(frame[i + 1] - this.prevFrame[i + 1]) +
        Math.abs(frame[i + 2] - this.prevFrame[i + 2]);
      if (d > 55) changed++;
    }
    this.prevFrame.set(frame);
    return Math.min(1, changed / ((frame.length / 16) * 0.22));
  }

  _drawPoseOverlay(landmarks, w, h) {
    const ctx = this.ctx;
    const pairs = [
      [11, 12], [11, 13], [13, 15], [12, 14], [14, 16],
      [11, 23], [12, 24], [23, 24], [23, 25], [25, 27], [24, 26], [26, 28]
    ];
    ctx.strokeStyle = "#51cf66";
    ctx.lineWidth = 3;
    for (const [a, b] of pairs) {
      const p1 = landmarks[a];
      const p2 = landmarks[b];
      if (!p1 || !p2 || p1.visibility < 0.3 || p2.visibility < 0.3) continue;
      ctx.beginPath();
      ctx.moveTo(p1.x * w, p1.y * h);
      ctx.lineTo(p2.x * w, p2.y * h);
      ctx.stroke();
    }
    ctx.fillStyle = "#ffd43b";
    for (const idx of [0, 11, 12, 15, 16, 23, 24]) {
      const p = landmarks[idx];
      if (!p || p.visibility < 0.3) continue;
      ctx.beginPath();
      ctx.arc(p.x * w, p.y * h, 5, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  _drawZoneOverlay(leftM, centerM, rightM, topM) {
    const ctx = this.ctx;
    const w = this.overlay.width;
    const h = this.overlay.height;
    ctx.clearRect(0, 0, w, h);

    // Draw subtle 3-lane guide lines (note overlay canvas is mirrored by CSS, so draw normal coords)
    ctx.strokeStyle = "rgba(255, 255, 255, 0.35)";
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 6]);
    ctx.beginPath();
    ctx.moveTo(w * 0.35, 0);
    ctx.lineTo(w * 0.35, h);
    ctx.moveTo(w * 0.65, 0);
    ctx.lineTo(w * 0.65, h);
    ctx.moveTo(0, h * 0.3);
    ctx.lineTo(w, h * 0.3);
    ctx.stroke();
    ctx.setLineDash([]);

    // Highlight active jump/top zone
    if (topM > 28) {
      ctx.fillStyle = "rgba(81, 207, 102, 0.25)";
      ctx.fillRect(0, 0, w, h * 0.3);
    }
  }
}

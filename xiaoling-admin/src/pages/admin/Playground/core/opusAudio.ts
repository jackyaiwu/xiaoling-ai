// Opus 16kHz/1ch/60ms (960 samples) 实时双向语音编解码与流式播放/录制引擎
// 100% 同构 ESP32 硬件音频管道规范

declare global {
  interface Window {
    Module?: any;
    ModuleInstance?: any;
    webkitAudioContext?: typeof AudioContext;
  }
}

export interface AudioBufferStats {
  pendingDecode: number;
  pendingPlay: number;
  totalPending: number;
  txFrames: number;
  rxFrames: number;
}

type LogCallback = (
  msg: string,
  level?: "info" | "success" | "warning" | "error" | "debug"
) => void;

let libOpusLoadPromise: Promise<any> | null = null;

function probeGlobalOpusModule(): any | null {
  if (
    window.ModuleInstance &&
    typeof window.ModuleInstance._opus_decoder_get_size === "function"
  ) {
    return window.ModuleInstance;
  }
  if (typeof window.Module !== "undefined") {
    const candidate = window.Module.instance ?? window.Module;
    if (candidate && typeof candidate._opus_decoder_get_size === "function") {
      window.ModuleInstance = candidate;
      return candidate;
    }
  }
  return null;
}

export async function ensureLibOpusLoaded(onLog?: LogCallback): Promise<any> {
  const existing = probeGlobalOpusModule();
  if (existing) {
    return existing;
  }

  if (!libOpusLoadPromise) {
    libOpusLoadPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "/lib/libopus.js";
      script.async = true;
      script.onload = () => {
        const checkReady = (attempts = 0) => {
          const readyMod = probeGlobalOpusModule();
          if (readyMod) {
            onLog?.("Opus WebAssembly 编解码库加载就绪 (16kHz/60ms)", "success");
            resolve(readyMod);
          } else if (attempts < 30) {
            setTimeout(() => checkReady(attempts + 1), 100);
          } else {
            reject(new Error("Opus 编解码函数初始化超时"));
          }
        };
        checkReady();
      };
      script.onerror = () => {
        libOpusLoadPromise = null;
        reject(new Error("加载 /lib/libopus.js 失败"));
      };
      document.head.appendChild(script);
    });
  }

  return libOpusLoadPromise;
}

export class OpusEncoderWrapper {
  private mod: any;
  private encoderPtr: number | null = null;
  readonly sampleRate = 16000;
  readonly channels = 1;
  readonly frameSize = 960; // 60ms @ 16kHz
  readonly maxPacketSize = 4000;

  constructor(mod: any) {
    this.mod = mod;
    this.init();
  }

  private setCtlInt32(request: number, value: number) {
    const argPtr = this.mod._malloc(4);
    if (!argPtr) return;
    try {
      this.mod.HEAP32[argPtr >> 2] = value;
      this.mod._opus_encoder_ctl(this.encoderPtr, request, argPtr);
    } finally {
      this.mod._free(argPtr);
    }
  }

  init(): boolean {
    if (this.encoderPtr) return true;
    try {
      const encoderSize = this.mod._opus_encoder_get_size(this.channels);
      this.encoderPtr = this.mod._malloc(encoderSize);
      if (!this.encoderPtr) throw new Error("无法分配 Opus 编码器内存");

      const err = this.mod._opus_encoder_init(
        this.encoderPtr,
        this.sampleRate,
        this.channels,
        2048 // OPUS_APPLICATION_VOIP
      );
      if (err < 0) throw new Error(`Opus 编码器初始化失败: ${err}`);

      // Emscripten _opus_encoder_ctl 要求第 3 个参数为 HEAP32 中的指针地址
      // 注意：严禁开启 DTX (4016=0)，因为服务端要求静音帧也保持 >=3 字节以驱动 SileroVAD 检测句子结束
      this.setCtlInt32(4002, 16000); // OPUS_SET_BITRATE = 16000
      this.setCtlInt32(4010, 5); // OPUS_SET_COMPLEXITY = 5
      this.setCtlInt32(4016, 0); // OPUS_SET_DTX = 0
      return true;
    } catch {
      this.destroy();
      return false;
    }
  }

  encode(pcmData: Int16Array): Uint8Array | null {
    if (!this.encoderPtr && !this.init()) return null;
    try {
      const pcmPtr = this.mod._malloc(pcmData.length * 2);
      for (let i = 0; i < pcmData.length; i++) {
        this.mod.HEAP16[(pcmPtr >> 1) + i] = pcmData[i];
      }
      const outPtr = this.mod._malloc(this.maxPacketSize);
      const encodedLen = this.mod._opus_encode(
        this.encoderPtr,
        pcmPtr,
        this.frameSize,
        outPtr,
        this.maxPacketSize
      );
      if (encodedLen < 0) {
        this.mod._free(pcmPtr);
        this.mod._free(outPtr);
        return null;
      }
      const opusData = new Uint8Array(encodedLen);
      for (let i = 0; i < encodedLen; i++) {
        opusData[i] = this.mod.HEAPU8[outPtr + i];
      }
      this.mod._free(pcmPtr);
      this.mod._free(outPtr);
      return opusData;
    } catch {
      return null;
    }
  }

  destroy() {
    if (this.encoderPtr && this.mod) {
      this.mod._free(this.encoderPtr);
      this.encoderPtr = null;
    }
  }
}

export class OpusDecoderWrapper {
  private mod: any;
  private decoderPtr: number | null = null;
  readonly sampleRate = 16000;
  readonly channels = 1;
  readonly frameSize = 960;

  constructor(mod: any) {
    this.mod = mod;
    this.init();
  }

  init(): boolean {
    if (this.decoderPtr) return true;
    try {
      const decoderSize = this.mod._opus_decoder_get_size(this.channels);
      this.decoderPtr = this.mod._malloc(decoderSize);
      if (!this.decoderPtr) throw new Error("无法分配 Opus 解码器内存");

      const err = this.mod._opus_decoder_init(
        this.decoderPtr,
        this.sampleRate,
        this.channels
      );
      if (err < 0) throw new Error(`Opus 解码器初始化失败: ${err}`);
      return true;
    } catch {
      this.destroy();
      return false;
    }
  }

  decode(opusData: Uint8Array): Int16Array {
    if (!this.decoderPtr && !this.init()) return new Int16Array(0);
    try {
      const opusPtr = this.mod._malloc(opusData.length);
      this.mod.HEAPU8.set(opusData, opusPtr);
      const pcmPtr = this.mod._malloc(this.frameSize * 2);

      const decodedSamples = this.mod._opus_decode(
        this.decoderPtr,
        opusPtr,
        opusData.length,
        pcmPtr,
        this.frameSize,
        0
      );

      if (decodedSamples < 0) {
        this.mod._free(opusPtr);
        this.mod._free(pcmPtr);
        return new Int16Array(0);
      }

      const decodedData = new Int16Array(decodedSamples);
      for (let i = 0; i < decodedSamples; i++) {
        decodedData[i] = this.mod.HEAP16[(pcmPtr >> 1) + i];
      }

      this.mod._free(opusPtr);
      this.mod._free(pcmPtr);
      return decodedData;
    } catch {
      return new Int16Array(0);
    }
  }

  destroy() {
    if (this.decoderPtr && this.mod) {
      this.mod._free(this.decoderPtr);
      this.decoderPtr = null;
    }
  }
}

export class HardwareAudioController {
  private isDestroyed = false;
  private audioContext: AudioContext | null = null;
  private opusEncoder: OpusEncoderWrapper | null = null;
  private opusDecoder: OpusDecoderWrapper | null = null;
  private mod: any = null;

  // Player state: 零死锁流式 PCM 队列与自适应 Jitter 缓冲调度
  private pcmChunkQueue: Float32Array[] = [];
  private scheduledEndTime = 0;
  private currentSources: Set<AudioBufferSourceNode> = new Set();
  private jitterBufferReady = false;
  private jitterTimer: number | null = null;

  // Recorder state
  public isRecording = false;
  private mediaStream: MediaStream | null = null;
  private audioSource: MediaStreamAudioSourceNode | null = null;
  private analyser: AnalyserNode | null = null;
  private scriptProcessor: ScriptProcessorNode | null = null;
  private silentGainNode: GainNode | null = null;
  private pcmDataBuffer = new Int16Array(0);
  private visAnimFrame: number | null = null;
  private websocket: WebSocket | null = null;

  // Counters
  public txFrames = 0;
  public rxFrames = 0;

  private onLog?: LogCallback;
  public onVisualizerUpdate?: (freqData: Uint8Array) => void;
  public onMicError?: (errorMessage: string) => void;

  constructor(onLog?: LogCallback) {
    this.onLog = onLog;
  }

  getAudioContext(): AudioContext {
    if (!this.audioContext || this.audioContext.state === "closed") {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      // 不强行在主 AudioContext 锁死 sampleRate: 16000，完美适配 macOS/Safari/Chrome 原生声卡输出
      // Web Audio 的 createBuffer(1, n, 16000) 自动以高质量重采样输出至硬件
      this.audioContext = new AudioCtx({
        latencyHint: "interactive",
      });
    }
    return this.audioContext;
  }

  async resumeContext() {
    if (this.isDestroyed) return;
    const ctx = this.getAudioContext();
    if (ctx.state === "suspended") {
      try {
        await ctx.resume();
      } catch {
        // Ignore until user gesture
      }
    }
  }

  async init(): Promise<boolean> {
    if (this.isDestroyed) return false;
    try {
      const mod = await ensureLibOpusLoaded(this.onLog);
      if (this.isDestroyed) return false;
      this.mod = mod;
      if (!this.opusEncoder) {
        this.opusEncoder = new OpusEncoderWrapper(mod);
      }
      if (!this.opusDecoder) {
        this.opusDecoder = new OpusDecoderWrapper(mod);
      }
      return true;
    } catch (err: any) {
      this.onLog?.(`音频引擎初始化失败: ${err.message}`, "error");
      return false;
    }
  }

  setWebSocket(ws: WebSocket | null) {
    this.websocket = ws;
  }

  /**
   * 接收服务端下发的 16kHz/60ms Opus 二进制音频帧
   * 直接解码为 Float32 PCM 并送入连续无死锁 Web Audio 播放管道
   */
  enqueueAudioData(opusData: Uint8Array) {
    if (this.isDestroyed || !opusData || opusData.length === 0) return;
    this.resumeContext();
    this.rxFrames += 1;

    if (!this.opusDecoder) {
      if (this.mod) {
        this.opusDecoder = new OpusDecoderWrapper(this.mod);
      } else {
        return;
      }
    }

    const pcmInt16 = this.opusDecoder.decode(opusData);
    if (!pcmInt16 || pcmInt16.length === 0) return;

    const float32 = new Float32Array(pcmInt16.length);
    for (let i = 0; i < pcmInt16.length; i++) {
      float32[i] = pcmInt16[i] / 32768.0;
    }
    this.pcmChunkQueue.push(float32);

    if (this.jitterBufferReady) {
      this.scheduleQueuedChunks();
    } else {
      // 预缓冲 2 个包 (120ms) 消除网络抖动，或超时 80ms 自动起播，杜绝任何死锁卡顿
      if (this.pcmChunkQueue.length >= 2) {
        if (this.jitterTimer !== null) {
          window.clearTimeout(this.jitterTimer);
          this.jitterTimer = null;
        }
        this.jitterBufferReady = true;
        this.scheduleQueuedChunks();
      } else if (this.jitterTimer === null) {
        this.jitterTimer = window.setTimeout(() => {
          this.jitterTimer = null;
          this.jitterBufferReady = true;
          this.scheduleQueuedChunks();
        }, 80);
      }
    }
  }

  private scheduleQueuedChunks() {
    if (this.isDestroyed || this.pcmChunkQueue.length === 0) return;
    const ctx = this.getAudioContext();
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }

    const now = ctx.currentTime;
    let startTime = Math.max(now + 0.005, this.scheduledEndTime);

    while (this.pcmChunkQueue.length > 0) {
      const chunk = this.pcmChunkQueue.shift()!;
      const audioBuffer = ctx.createBuffer(1, chunk.length, 16000);
      audioBuffer.copyToChannel(chunk, 0);

      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(ctx.destination);
      source.start(startTime);

      this.currentSources.add(source);
      source.onended = () => {
        this.currentSources.delete(source);
        if (this.currentSources.size === 0 && this.pcmChunkQueue.length === 0) {
          this.jitterBufferReady = false;
        }
      };

      startTime += audioBuffer.duration;
    }

    this.scheduledEndTime = startTime;
  }

  clearAllAudio() {
    if (this.jitterTimer !== null) {
      window.clearTimeout(this.jitterTimer);
      this.jitterTimer = null;
    }
    this.jitterBufferReady = false;
    this.pcmChunkQueue = [];

    for (const src of this.currentSources) {
      try {
        src.stop();
        src.disconnect();
      } catch {
        // Ignore
      }
    }
    this.currentSources.clear();

    if (this.audioContext) {
      this.scheduledEndTime = this.audioContext.currentTime;
    }
  }

  getAudioStats(): AudioBufferStats {
    let pendingSamples = 0;
    for (const chunk of this.pcmChunkQueue) {
      pendingSamples += chunk.length;
    }
    let scheduledRemainingSamples = 0;
    if (
      this.audioContext &&
      this.scheduledEndTime > this.audioContext.currentTime
    ) {
      scheduledRemainingSamples = Math.floor(
        (this.scheduledEndTime - this.audioContext.currentTime) * 16000
      );
    }
    const totalPending = Math.ceil(
      (pendingSamples + scheduledRemainingSamples) / 960
    );
    return {
      pendingDecode: 0,
      pendingPlay: totalPending,
      totalPending,
      txFrames: this.txFrames,
      rxFrames: this.rxFrames,
    };
  }

  resetFrameCounters() {
    this.txFrames = 0;
    this.rxFrames = 0;
  }

  async playSuccessSound() {
    if (this.isDestroyed) return;
    const ctx = this.getAudioContext();
    await this.resumeContext();

    try {
      const resp = await fetch("/sounds/success.ogg");
      if (resp.ok) {
        const arrayBuf = await resp.arrayBuffer();
        const audioBuffer = await ctx.decodeAudioData(arrayBuf);
        const source = ctx.createBufferSource();
        const gain = ctx.createGain();
        gain.gain.value = 0.85;
        source.buffer = audioBuffer;
        source.connect(gain);
        gain.connect(ctx.destination);
        source.start(0);
        return;
      }
    } catch {
      // Fallback to Web Audio synthesized chime
    }

    try {
      const now = ctx.currentTime;
      const osc1 = ctx.createOscillator();
      const osc2 = ctx.createOscillator();
      const gain = ctx.createGain();

      osc1.type = "sine";
      osc1.frequency.setValueAtTime(523.25, now);
      osc2.type = "sine";
      osc2.frequency.setValueAtTime(659.25, now + 0.12);

      gain.gain.setValueAtTime(0.3, now);
      gain.gain.exponentialRampToValueAtTime(0.01, now + 0.4);

      osc1.connect(gain);
      osc2.connect(gain);
      gain.connect(ctx.destination);

      osc1.start(now);
      osc1.stop(now + 0.12);
      osc2.start(now + 0.12);
      osc2.stop(now + 0.4);
    } catch {
      // Ignore
    }
  }

  // ==================== 麦克风实时采集与 60ms Opus 推流 ====================
  private downsampleTo16k(
    input: Float32Array,
    inputSampleRate: number
  ): Int16Array {
    if (inputSampleRate === 16000) {
      const int16 = new Int16Array(input.length);
      for (let i = 0; i < input.length; i++) {
        const s = Math.max(-1, Math.min(1, input[i]));
        int16[i] = s < 0 ? s * 32768 : s * 32767;
      }
      return int16;
    }
    const ratio = inputSampleRate / 16000;
    const outLength = Math.floor(input.length / ratio);
    const int16 = new Int16Array(outLength);
    for (let i = 0; i < outLength; i++) {
      const srcIdx = Math.floor(i * ratio);
      const s = Math.max(-1, Math.min(1, input[srcIdx] || 0));
      int16[i] = s < 0 ? s * 32768 : s * 32767;
    }
    return int16;
  }

  async startRecording(): Promise<boolean> {
    if (this.isDestroyed) return false;
    if (this.isRecording) return true;
    try {
      await this.init();
      if (this.isDestroyed) return false;

      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        const msg =
          window.location.protocol === "http:" &&
          window.location.hostname !== "localhost" &&
          window.location.hostname !== "127.0.0.1"
            ? "当前通过非 localhost 的 HTTP 地址访问，浏览器安全策略禁用了麦克风 API，请使用 localhost 或 HTTPS 访问"
            : "当前浏览器环境不支持 getUserMedia 麦克风采集";
        this.onLog?.(msg, "error");
        this.onMicError?.(msg);
        return false;
      }

      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
      });

      if (this.isDestroyed) {
        this.mediaStream.getTracks().forEach((t) => t.stop());
        this.mediaStream = null;
        return false;
      }

      const ctx = this.getAudioContext();
      await this.resumeContext();

      const scriptNode = ctx.createScriptProcessor(2048, 1, 1);
      scriptNode.onaudioprocess = (event) => {
        if (!this.isRecording || this.isDestroyed) return;
        const input = event.inputBuffer.getChannelData(0);
        const sr = event.inputBuffer.sampleRate || ctx.sampleRate || 16000;
        const pcm16k = this.downsampleTo16k(input, sr);
        this.processPCMBuffer(pcm16k);
      };

      const silent = ctx.createGain();
      silent.gain.value = 0;
      this.silentGainNode = silent;

      this.audioSource = ctx.createMediaStreamSource(this.mediaStream);
      this.analyser = ctx.createAnalyser();
      this.analyser.fftSize = 256;

      this.audioSource.connect(this.analyser);
      this.audioSource.connect(scriptNode);
      scriptNode.connect(silent);
      silent.connect(ctx.destination);

      this.scriptProcessor = scriptNode;
      this.pcmDataBuffer = new Int16Array(0);
      this.isRecording = true;

      this.startVisualizerLoop();
      this.onLog?.(
        `麦克风实时拾音已启动 (输入采样率: ${ctx.sampleRate}Hz -> 16kHz/60ms Opus 推流)`,
        "success"
      );
      return true;
    } catch (err: any) {
      const detail =
        err?.name === "NotAllowedError"
          ? "麦克风权限被拒绝，请在浏览器地址栏左侧开启麦克风权限"
          : err?.name === "NotFoundError"
          ? "未检测到可用的麦克风设备"
          : err?.message || "未知错误";
      this.onLog?.(`启动麦克风失败: ${detail}`, "error");
      this.onMicError?.(`启动麦克风失败: ${detail}`);
      this.isRecording = false;
      return false;
    }
  }

  private startVisualizerLoop() {
    if (!this.analyser) return;
    const dataArray = new Uint8Array(this.analyser.frequencyBinCount);
    const draw = () => {
      if (!this.isRecording || !this.analyser || this.isDestroyed) return;
      this.analyser.getByteFrequencyData(dataArray);
      this.onVisualizerUpdate?.(dataArray);
      this.visAnimFrame = requestAnimationFrame(draw);
    };
    draw();
  }

  private processPCMBuffer(buffer: Int16Array) {
    if (!this.isRecording || this.isDestroyed) return;
    const merged = new Int16Array(this.pcmDataBuffer.length + buffer.length);
    merged.set(this.pcmDataBuffer);
    merged.set(buffer, this.pcmDataBuffer.length);
    this.pcmDataBuffer = merged;

    const samplesPerFrame = 960;
    while (this.pcmDataBuffer.length >= samplesPerFrame) {
      const frameData = this.pcmDataBuffer.slice(0, samplesPerFrame);
      this.pcmDataBuffer = this.pcmDataBuffer.slice(samplesPerFrame);
      this.encodeAndSendOpus(frameData);
    }
  }

  private encodeAndSendOpus(pcmData?: Int16Array) {
    if (!this.opusEncoder || this.isDestroyed) return;
    if (pcmData) {
      const opusData = this.opusEncoder.encode(pcmData);
      if (
        opusData &&
        opusData.length > 0 &&
        this.websocket &&
        this.websocket.readyState === WebSocket.OPEN
      ) {
        try {
          this.websocket.send(opusData);
          this.txFrames += 1;
        } catch {
          // Ignore send errors
        }
      }
    } else if (this.pcmDataBuffer.length > 0) {
      const padded = new Int16Array(960);
      padded.set(this.pcmDataBuffer.slice(0, 960));
      this.encodeAndSendOpus(padded);
      this.pcmDataBuffer = new Int16Array(0);
    }
  }

  stopRecording() {
    if (!this.isRecording) return;
    this.isRecording = false;

    if (this.visAnimFrame) {
      cancelAnimationFrame(this.visAnimFrame);
      this.visAnimFrame = null;
    }

    if (this.scriptProcessor) {
      try {
        this.scriptProcessor.onaudioprocess = null;
        this.scriptProcessor.disconnect();
      } catch {
        // Ignore
      }
      this.scriptProcessor = null;
    }

    if (this.silentGainNode) {
      try {
        this.silentGainNode.disconnect();
      } catch {
        // Ignore
      }
      this.silentGainNode = null;
    }

    if (this.audioSource) {
      try {
        this.audioSource.disconnect();
      } catch {
        // Ignore
      }
      this.audioSource = null;
    }

    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach((t) => t.stop());
      this.mediaStream = null;
    }

    this.pcmDataBuffer = new Int16Array(0);
    this.onVisualizerUpdate?.(new Uint8Array(64));
  }

  destroy() {
    this.isDestroyed = true;
    this.stopRecording();
    this.clearAllAudio();
    if (this.opusEncoder) {
      this.opusEncoder.destroy();
      this.opusEncoder = null;
    }
    if (this.opusDecoder) {
      this.opusDecoder.destroy();
      this.opusDecoder = null;
    }
    if (this.audioContext && this.audioContext.state !== "closed") {
      this.audioContext.close().catch(() => {});
      this.audioContext = null;
    }
  }
}

// 浏览器本地离线语音唤醒引擎 (ONNX Runtime Web + IndexedDB 模型缓存 + Kaldi Fbank + Zipformer2 KWS)
// 无需启动任何外部 Python 进程或额外端口，100% 在 Admin Portal 浏览器内完成模型下载缓存与实时语音唤醒

declare global {
  interface Window {
    ort?: any;
  }
}

export type WakewordEngineStatus =
  | "disabled"
  | "idle"
  | "downloading"
  | "initializing"
  | "ready"
  | "listening"
  | "paused_in_call"
  | "error";

export interface WakewordModelState {
  status: WakewordEngineStatus;
  progress: number; // 0 ~ 100
  cachedInIndexedDB: boolean;
  totalBytes: number;
  statusText: string;
  micLevel?: number; // 0 ~ 100 实时麦克风电平
  audioSuspended?: boolean;
  lastDetectedWord?: string;
  lastDetectedTime?: string;
  errorMessage?: string;
}

export const DEFAULT_WAKE_WORDS_LIST = ["你好小智"];

const STORAGE_ENABLED_KEY = "voiceai_admin_esp32_wakeword_enabled";
const IDB_NAME = "voiceai_admin_kws_model_cache_v1";
const IDB_STORE = "onnx_files";

const MODEL_FILES = [
  { key: "tokens.txt", url: "/models/kws/tokens.txt", approxBytes: 1638 },
  { key: "decoder.onnx", url: "/models/kws/decoder.onnx", approxBytes: 675840 },
  { key: "joiner.onnx", url: "/models/kws/joiner.onnx", approxBytes: 252928 },
  { key: "encoder.onnx", url: "/models/kws/encoder.onnx", approxBytes: 12582912 },
];

// 常用唤醒词汉字 -> 声母/带调韵母 Token 映射表 (对齐 sherpa-onnx WenetSpeech KWS 词表)
const CHAR_PINYIN_TOKENS: Record<string, string[]> = {
  你: ["n", "ǐ"],
  好: ["h", "ǎo"],
  小: ["x", "iǎo"],
  智: ["zh", "ì"],
};

// 去除声调并对常见平翘舌 / n-l 发音偏差做归一化，解决真人三声变调与口音导致严格匹配失败的问题
function normalizePinyinToken(token: string): string {
  let base = token
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
  if (base === "zh") base = "z";
  else if (base === "ch") base = "c";
  else if (base === "sh") base = "s";
  else if (base === "l") base = "n";
  return base;
}

function tokenEditDistance(a: string[], b: string[]): number {
  const m = a.length;
  const n = b.length;
  const dp: number[] = new Array(n + 1);
  for (let j = 0; j <= n; j++) dp[j] = j;
  for (let i = 1; i <= m; i++) {
    let prev = dp[0];
    dp[0] = i;
    for (let j = 1; j <= n; j++) {
      const temp = dp[j];
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      dp[j] = Math.min(dp[j] + 1, dp[j - 1] + 1, prev + cost);
      prev = temp;
    }
  }
  return dp[n];
}

export function loadStoredWakewordConfig(): {
  enabled: boolean;
  wakeWords: string[];
} {
  const rawEnabled = localStorage.getItem(STORAGE_ENABLED_KEY);
  // 默认关闭麦克风离线唤醒监听，需管理员显式开启后才申请麦克风权限 (NEW-11)
  const enabled = rawEnabled === null ? false : rawEnabled === "true";
  return { enabled, wakeWords: ["你好小智"] };
}

export function saveStoredWakewordConfig(enabled: boolean): void {
  localStorage.setItem(STORAGE_ENABLED_KEY, String(enabled));
}

function isValidCachedModelFile(key: string, buf: ArrayBuffer | null): boolean {
  if (!buf || buf.byteLength === 0) return false;
  if (key === "tokens.txt") {
    const text = new TextDecoder("utf-8").decode(buf);
    if (/<(!doctype|html)\b/i.test(text)) return false;
    let validLines = 0;
    for (const line of text.split(/\r?\n/u)) {
      const parts = line.trim().split(/\s+/);
      if (parts.length >= 2 && !Number.isNaN(parseInt(parts[1], 10))) {
        validLines++;
      }
    }
    return validLines >= 50;
  }
  // ONNX 模型文件不应过小或为 HTML 回退页
  if (buf.byteLength < 1024) return false;
  const head = new TextDecoder("utf-8").decode(buf.slice(0, 64));
  if (/<(!doctype|html)\b/i.test(head)) return false;
  return true;
}

// ==================== IndexedDB 模型持久化缓存 ====================
function openModelCacheDB(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(IDB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(IDB_STORE)) {
        db.createObjectStore(IDB_STORE);
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function getCachedFile(key: string): Promise<ArrayBuffer | null> {
  try {
    const db = await openModelCacheDB();
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readonly");
      const store = tx.objectStore(IDB_STORE);
      const req = store.get(key);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error);
    });
  } catch {
    return null;
  }
}

async function putCachedFile(key: string, data: ArrayBuffer): Promise<void> {
  try {
    const db = await openModelCacheDB();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      const store = tx.objectStore(IDB_STORE);
      const req = store.put(data, key);
      req.onsuccess = () => resolve();
      req.onerror = () => reject(req.error);
    });
  } catch {
    // Ignore IDB quota errors
  }
}

export async function clearCachedWakewordModels(): Promise<void> {
  try {
    const db = await openModelCacheDB();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      const store = tx.objectStore(IDB_STORE);
      const req = store.clear();
      req.onsuccess = () => resolve();
      req.onerror = () => reject(req.error);
    });
  } catch {
    // Ignore
  }
}

// 动态加载 /lib/ort.wasm.min.js
let ortLoadPromise: Promise<any> | null = null;

async function ensureOrtLoaded(): Promise<any> {
  if (window.ort && window.ort.InferenceSession) {
    return window.ort;
  }
  if (!ortLoadPromise) {
    ortLoadPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "/lib/ort.wasm.min.js";
      script.async = true;
      script.onload = () => {
        if (window.ort) {
          window.ort.env.wasm.wasmPaths = "/lib/";
          window.ort.env.wasm.numThreads = 1;
          resolve(window.ort);
        } else {
          reject(new Error("ONNX Runtime Web 对象未找到"));
        }
      };
      script.onerror = () => {
        ortLoadPromise = null;
        reject(new Error("加载 /lib/ort.wasm.min.js 失败"));
      };
      document.head.appendChild(script);
    });
  }
  return ortLoadPromise;
}

// 轻量级 80-dim Log-Mel Fbank 特征提取器 (16kHz, 25ms 窗长=400, 10ms 帧移=160, 512点 FFT)
class MelFbankExtractor {
  private readonly numBins = 80;
  private readonly sampleRate = 16000;
  private readonly frameLen = 400;
  private readonly frameShift = 160;
  private readonly fftSize = 512;
  private readonly hammingWindow: Float32Array;
  private readonly melFilters: Float32Array[];
  private sampleBuffer = new Float32Array(0);

  constructor() {
    this.hammingWindow = new Float32Array(this.frameLen);
    for (let i = 0; i < this.frameLen; i++) {
      this.hammingWindow[i] =
        0.54 - 0.46 * Math.cos((2 * Math.PI * i) / (this.frameLen - 1));
    }
    this.melFilters = this.buildMelFilterbank();
  }

  private hzToMel(hz: number): number {
    return 1127.0 * Math.log(1.0 + hz / 700.0);
  }

  private buildMelFilterbank(): Float32Array[] {
    const lowMel = this.hzToMel(20);
    const highMel = this.hzToMel(this.sampleRate / 2 - 400);
    const numFftBins = this.fftSize / 2 + 1;
    const fftBinWidth = this.sampleRate / this.fftSize;

    const melPoints = new Float32Array(this.numBins + 2);
    for (let i = 0; i < this.numBins + 2; i++) {
      melPoints[i] = lowMel + ((highMel - lowMel) * i) / (this.numBins + 1);
    }

    const filters: Float32Array[] = [];
    for (let m = 0; m < this.numBins; m++) {
      const leftMel = melPoints[m];
      const centerMel = melPoints[m + 1];
      const rightMel = melPoints[m + 2];
      const weights = new Float32Array(numFftBins);

      for (let k = 0; k < numFftBins; k++) {
        const freq = k * fftBinWidth;
        const mel = this.hzToMel(freq);
        if (mel > leftMel && mel <= centerMel) {
          weights[k] = (mel - leftMel) / (centerMel - leftMel);
        } else if (mel > centerMel && mel < rightMel) {
          weights[k] = (rightMel - mel) / (rightMel - centerMel);
        }
      }
      filters.push(weights);
    }
    return filters;
  }

  private radix2FFT(real: Float32Array, imag: Float32Array) {
    const n = real.length;
    let j = 0;
    for (let i = 0; i < n; i++) {
      if (i < j) {
        const tr = real[i];
        real[i] = real[j];
        real[j] = tr;
        const ti = imag[i];
        imag[i] = imag[j];
        imag[j] = ti;
      }
      let m = n >> 1;
      while (m >= 1 && j >= m) {
        j -= m;
        m >>= 1;
      }
      j += m;
    }

    for (let s = 1; s <= Math.log2(n); s++) {
      const m = 1 << s;
      const half = m >> 1;
      const theta = (-2 * Math.PI) / m;
      const wpr = Math.cos(theta);
      const wpi = Math.sin(theta);

      for (let k = 0; k < n; k += m) {
        let wr = 1.0;
        let wi = 0.0;
        for (let idx = 0; idx < half; idx++) {
          const i1 = k + idx;
          const i2 = i1 + half;
          const tr = wr * real[i2] - wi * imag[i2];
          const ti = wr * imag[i2] + wi * real[i2];
          real[i2] = real[i1] - tr;
          imag[i2] = imag[i1] - ti;
          real[i1] += tr;
          imag[i1] += ti;
          const nextWr = wr * wpr - wi * wpi;
          wi = wr * wpi + wi * wpr;
          wr = nextWr;
        }
      }
    }
  }

  acceptWaveform(samples: Float32Array): Float32Array[] {
    const merged = new Float32Array(this.sampleBuffer.length + samples.length);
    merged.set(this.sampleBuffer);
    merged.set(samples, this.sampleBuffer.length);
    this.sampleBuffer = merged;

    const frames: Float32Array[] = [];
    const numFftBins = this.fftSize / 2 + 1;

    while (this.sampleBuffer.length >= this.frameLen) {
      const rawFrame = this.sampleBuffer.subarray(0, this.frameLen);
      this.sampleBuffer = this.sampleBuffer.slice(this.frameShift);

      const real = new Float32Array(this.fftSize);
      const imag = new Float32Array(this.fftSize);

      let mean = 0;
      for (let i = 0; i < this.frameLen; i++) mean += rawFrame[i];
      mean /= this.frameLen;

      for (let i = this.frameLen - 1; i >= 0; i--) {
        const cur = rawFrame[i] - mean;
        const prev = i > 0 ? rawFrame[i - 1] - mean : cur;
        const preemph = cur - 0.97 * prev;
        real[i] = preemph * this.hammingWindow[i];
      }

      this.radix2FFT(real, imag);

      const power = new Float32Array(numFftBins);
      for (let k = 0; k < numFftBins; k++) {
        power[k] = real[k] * real[k] + imag[k] * imag[k];
      }

      const fbank = new Float32Array(this.numBins);
      for (let m = 0; m < this.numBins; m++) {
        const weights = this.melFilters[m];
        let energy = 0;
        for (let k = 0; k < numFftBins; k++) {
          energy += weights[k] * power[k];
        }
        fbank[m] = Math.log(Math.max(energy, 1e-10));
      }
      frames.push(fbank);
    }

    return frames;
  }

  reset() {
    this.sampleBuffer = new Float32Array(0);
  }
}

export class BrowserWakewordEngine {
  private enabled = false;
  private wakeWords: string[] = [...DEFAULT_WAKE_WORDS_LIST];
  private state: WakewordModelState = {
    status: "idle",
    progress: 0,
    cachedInIndexedDB: false,
    totalBytes: 0,
    statusText: "未初始化",
  };

  private ort: any = null;
  private encoderSession: any = null;
  private decoderSession: any = null;
  private joinerSession: any = null;
  private idToToken = new Map<number, string>();
  private keywordTokenPatterns: Array<{
    word: string;
    tokens: string[];
    normalizedTokens: string[];
  }> = [];

  private fbankExtractor = new MelFbankExtractor();
  private fbankQueue: Float32Array[] = [];
  private encoderStates: Record<string, any> = {};
  private contextTokens = [0, 0];
  private cachedContextKey = "";
  private cachedDecoderOut: any = null;
  private recentDecodedTokens: string[] = [];
  private isInferring = false;
  private lastTriggerTime = 0;
  private voiceHangoverChunks = 0;
  private preRollChunks: Float32Array[] = [];
  private lastLevelUpdateTime = 0;

  // Audio capture for purely local ONNX wakeword listening (严禁调用云端 SpeechRecognition NEW-11)
  private micStream: MediaStream | null = null;
  private audioCtx: AudioContext | null = null;
  private micSource: MediaStreamAudioSourceNode | null = null;
  private scriptProcessor: ScriptProcessorNode | null = null;
  private silentGain: GainNode | null = null;
  private unlockGestureCleanup: (() => void) | null = null;
  private isListening = false;
  private isPausedForCall = false;
  private isDestroyed = false;

  private onStateChange?: (state: WakewordModelState) => void;
  private onWakewordDetected?: (wakeWord: string) => void;
  private onLog?: (
    msg: string,
    level?: "info" | "success" | "warning" | "error"
  ) => void;

  constructor(options?: {
    onStateChange?: (state: WakewordModelState) => void;
    onWakewordDetected?: (wakeWord: string) => void;
    onLog?: (
      msg: string,
      level?: "info" | "success" | "warning" | "error"
    ) => void;
  }) {
    this.onStateChange = options?.onStateChange;
    this.onWakewordDetected = options?.onWakewordDetected;
    this.onLog = options?.onLog;

    const cfg = loadStoredWakewordConfig();
    this.enabled = cfg.enabled;
    this.wakeWords = cfg.wakeWords;
    this.rebuildKeywordPatterns();
  }

  private updateState(partial: Partial<WakewordModelState>) {
    if (this.isDestroyed) return;
    this.state = { ...this.state, ...partial };
    this.onStateChange?.({ ...this.state });
  }

  private rebuildKeywordPatterns() {
    this.keywordTokenPatterns = this.wakeWords.map((word) => {
      const tokens: string[] = [];
      for (const ch of word) {
        const mapped = CHAR_PINYIN_TOKENS[ch];
        if (mapped) {
          tokens.push(...mapped);
        }
      }
      const normalizedTokens = tokens.map(normalizePinyinToken);
      return { word, tokens, normalizedTokens };
    });
  }

  private initEncoderStates() {
    if (!this.ort) return;
    const Tensor = this.ort.Tensor;
    const leftLens = [64, 32, 16, 8, 16, 32];
    const keyDims = [128, 128, 128, 256, 128, 128];
    const valDims = [48, 48, 48, 96, 48, 48];
    const convKernels = [15, 15, 7, 7, 7, 15];

    const states: Record<string, any> = {};
    for (let i = 0; i < 6; i++) {
      const l = leftLens[i];
      const kd = keyDims[i];
      const vd = valDims[i];
      const ck = convKernels[i];
      states[`cached_key_${i}`] = new Tensor(
        "float32",
        new Float32Array(l * 1 * kd),
        [l, 1, kd]
      );
      states[`cached_nonlin_attn_${i}`] = new Tensor(
        "float32",
        new Float32Array(1 * 1 * l * 96),
        [1, 1, l, 96]
      );
      states[`cached_val1_${i}`] = new Tensor(
        "float32",
        new Float32Array(l * 1 * vd),
        [l, 1, vd]
      );
      states[`cached_val2_${i}`] = new Tensor(
        "float32",
        new Float32Array(l * 1 * vd),
        [l, 1, vd]
      );
      states[`cached_conv1_${i}`] = new Tensor(
        "float32",
        new Float32Array(1 * 128 * ck),
        [1, 128, ck]
      );
      states[`cached_conv2_${i}`] = new Tensor(
        "float32",
        new Float32Array(1 * 128 * ck),
        [1, 128, ck]
      );
    }
    states["embed_states"] = new Tensor(
      "float32",
      new Float32Array(1 * 128 * 3 * 19),
      [1, 128, 3, 19]
    );
    states["processed_lens"] = new Tensor(
      "int64",
      BigInt64Array.from([0n]),
      [1]
    );
    this.encoderStates = states;
    this.contextTokens = [0, 0];
    this.cachedContextKey = "";
    this.cachedDecoderOut = null;
    this.recentDecodedTokens = [];
  }

  // 下载并缓存 4 个离线唤醒模型文件到浏览器 IndexedDB，然后初始化 ONNX Session
  async ensureModelLoaded(forceRedownload = false): Promise<boolean> {
    if (this.isDestroyed) return false;
    if (
      !forceRedownload &&
      this.encoderSession &&
      this.decoderSession &&
      this.joinerSession
    ) {
      return true;
    }

    try {
      if (forceRedownload) {
        await clearCachedWakewordModels();
        this.encoderSession = null;
        this.decoderSession = null;
        this.joinerSession = null;
      }

      this.updateState({
        status: "downloading",
        progress: 5,
        statusText: "正在检查浏览器本地语音唤醒模型缓存...",
        errorMessage: undefined,
      });

      const buffers: Record<string, ArrayBuffer> = {};
      let totalLoaded = 0;
      const totalExpected = MODEL_FILES.reduce((s, f) => s + f.approxBytes, 0);
      let allFromCache = true;

      for (const file of MODEL_FILES) {
        if (this.isDestroyed) return false;
        let buf = forceRedownload ? null : await getCachedFile(file.key);
        if (buf && isValidCachedModelFile(file.key, buf)) {
          buffers[file.key] = buf;
          totalLoaded += buf.byteLength;
          this.updateState({
            progress: Math.min(
              85,
              Math.round((totalLoaded / totalExpected) * 80) + 5
            ),
            totalBytes: totalLoaded,
            statusText: `从本地 IndexedDB 加载 ${file.key}...`,
          });
        } else {
          allFromCache = false;
          this.updateState({
            status: "downloading",
            statusText: `正在下载离线唤醒模型 ${file.key} 到浏览器本地...`,
          });

          const resp = await fetch(file.url, { cache: "no-store" });
          if (!resp.ok) {
            throw new Error(`下载模型文件 ${file.url} 失败 (${resp.status})`);
          }
          const contentType = resp.headers.get("content-type") || "";
          if (contentType.toLowerCase().includes("text/html")) {
            throw new Error(`模型文件 ${file.url} 返回了异常 HTML 页面，请检查静态资源部署`);
          }

          const reader = resp.body?.getReader();
          if (reader) {
            const chunks: Uint8Array[] = [];
            let received = 0;
            while (true) {
              const { done, value } = await reader.read();
              if (done) break;
              if (value) {
                chunks.push(value);
                received += value.byteLength;
                const currentTotal = totalLoaded + received;
                this.updateState({
                  progress: Math.min(
                    85,
                    Math.round((currentTotal / totalExpected) * 80) + 5
                  ),
                  totalBytes: currentTotal,
                  statusText: `正在下载模型 ${file.key} (${(
                    currentTotal /
                    1024 /
                    1024
                  ).toFixed(1)} MB)...`,
                });
              }
            }
            const merged = new Uint8Array(received);
            let offset = 0;
            for (const c of chunks) {
              merged.set(c, offset);
              offset += c.byteLength;
            }
            buf = merged.buffer;
          } else {
            buf = await resp.arrayBuffer();
          }

          if (!isValidCachedModelFile(file.key, buf)) {
            throw new Error(`模型文件 ${file.key} 内容校验失败，请重试`);
          }

          await putCachedFile(file.key, buf);
          buffers[file.key] = buf;
          totalLoaded += buf.byteLength;
        }
      }

      if (this.isDestroyed) return false;

      // 解析 tokens.txt
      const tokensText = new TextDecoder("utf-8").decode(buffers["tokens.txt"]);
      this.idToToken.clear();
      tokensText.split(/\r?\n/u).forEach((line) => {
        const trimmed = line.trim();
        if (!trimmed) return;
        const parts = trimmed.split(/\s+/);
        if (parts.length >= 2) {
          const tok = parts[0];
          const id = parseInt(parts[1], 10);
          if (!Number.isNaN(id)) {
            this.idToToken.set(id, tok);
          }
        }
      });

      this.updateState({
        status: "initializing",
        progress: 90,
        cachedInIndexedDB: true,
        totalBytes: totalLoaded,
        statusText: "正在初始化浏览器 WebAssembly 离线唤醒推理引擎...",
      });

      this.ort = await ensureOrtLoaded();
      if (this.isDestroyed) return false;

      const sessionOpts = { executionProviders: ["wasm"] };
      const [enc, dec, joi] = await Promise.all([
        this.ort.InferenceSession.create(buffers["encoder.onnx"], sessionOpts),
        this.ort.InferenceSession.create(buffers["decoder.onnx"], sessionOpts),
        this.ort.InferenceSession.create(buffers["joiner.onnx"], sessionOpts),
      ]);

      if (this.isDestroyed) return false;

      this.encoderSession = enc;
      this.decoderSession = dec;
      this.joinerSession = joi;
      this.initEncoderStates();

      const mb = (totalLoaded / 1024 / 1024).toFixed(1);
      this.onLog?.(
        `离线语音唤醒模型已就绪 (${mb}MB，${
          allFromCache ? "命中浏览器 IndexedDB 缓存" : "已下载并缓存至浏览器本地"
        })`,
        "success"
      );

      this.updateState({
        status: this.enabled ? "ready" : "disabled",
        progress: 100,
        cachedInIndexedDB: true,
        totalBytes: totalLoaded,
        statusText: `离线模型已就绪 (${mb} MB · 本地缓存)`,
      });

      return true;
    } catch (err: any) {
      if (this.isDestroyed) return false;
      this.onLog?.(`离线唤醒模型加载失败: ${err.message}`, "error");
      this.updateState({
        status: "error",
        statusText: `模型加载失败: ${err.message}`,
        errorMessage: err.message,
      });
      return false;
    }
  }

  async startListening(): Promise<boolean> {
    if (this.isDestroyed) return false;
    if (!this.enabled) {
      this.updateState({
        status: "disabled",
        statusText: "离线语音唤醒已禁用",
      });
      return false;
    }
    if (this.isPausedForCall) {
      this.updateState({
        status: "paused_in_call",
        statusText: "通话进行中 (挂断后自动恢复唤醒监听)",
      });
      return false;
    }
    if (this.isListening) return true;

    const loaded = await this.ensureModelLoaded();
    if (!loaded || this.isDestroyed || this.isPausedForCall || !this.enabled) {
      return false;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          sampleRate: 16000,
          channelCount: 1,
        },
      });

      if (this.isDestroyed || this.isPausedForCall || !this.enabled) {
        stream.getTracks().forEach((t) => t.stop());
        return false;
      }

      this.micStream = stream;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      this.audioCtx = new AudioCtx({ sampleRate: 16000 });
      if (this.audioCtx.state === "suspended") {
        // 无用户手势时 resume() 可能挂起不 resolve，设 300ms 超时防止卡死
        await Promise.race([
          this.audioCtx.resume().catch(() => {}),
          new Promise((r) => setTimeout(r, 300)),
        ]);
      }

      const actualSampleRate = this.audioCtx.sampleRate || 16000;
      const source = this.audioCtx.createMediaStreamSource(this.micStream);
      this.micSource = source;
      this.scriptProcessor = this.audioCtx.createScriptProcessor(4096, 1, 1);

      this.fbankExtractor.reset();
      this.fbankQueue = [];
      this.voiceHangoverChunks = 0;
      this.preRollChunks = [];
      this.lastLevelUpdateTime = 0;
      this.initEncoderStates();

      const downsampleTo16k = (input: Float32Array): Float32Array => {
        if (actualSampleRate === 16000) {
          return new Float32Array(input);
        }
        const ratio = actualSampleRate / 16000;
        const outLen = Math.floor(input.length / ratio);
        const pcm16k = new Float32Array(outLen);
        for (let i = 0; i < outLen; i++) {
          const idx = i * ratio;
          const low = Math.floor(idx);
          const high = Math.min(low + 1, input.length - 1);
          const w = idx - low;
          pcm16k[i] = input[low] * (1 - w) + input[high] * w;
        }
        return pcm16k;
      };

      this.scriptProcessor.onaudioprocess = (event) => {
        if (!this.isListening || this.isPausedForCall || this.isDestroyed) return;
        const input = event.inputBuffer.getChannelData(0);

        let sumSq = 0;
        for (let i = 0; i < input.length; i++) {
          sumSq += input[i] * input[i];
        }
        const rms = Math.sqrt(sumSq / Math.max(1, input.length));

        const now = performance.now();
        if (now - this.lastLevelUpdateTime >= 120) {
          this.lastLevelUpdateTime = now;
          const micLevel = Math.min(100, Math.round(rms * 500));
          if (micLevel !== this.state.micLevel || this.state.audioSuspended) {
            this.updateState({
              micLevel,
              audioSuspended: false,
              statusText: `正在本地监听唤醒词 (${this.wakeWords[0] || "你好小智"}...)`,
            });
          }
        }

        const pcm16k = downsampleTo16k(input);

        // RMS 语音能量门限 + 2 块前导环形缓冲 (约 0.5s)：
        // 静音时跳过 ONNX 推理保证主线程流畅，一旦开口立刻连同前导轻音帧一起送入模型，避免吃掉首字“你”
        if (rms > 0.0025) {
          const wasSilent = this.voiceHangoverChunks === 0;
          this.voiceHangoverChunks = 12;
          if (wasSilent && this.preRollChunks.length > 0) {
            for (const prevChunk of this.preRollChunks) {
              const prevFrames = this.fbankExtractor.acceptWaveform(prevChunk);
              if (prevFrames.length > 0) {
                this.fbankQueue.push(...prevFrames);
              }
            }
            this.preRollChunks = [];
          }
        } else if (this.voiceHangoverChunks > 0) {
          this.voiceHangoverChunks--;
        } else {
          this.preRollChunks.push(pcm16k);
          if (this.preRollChunks.length > 2) {
            this.preRollChunks.shift();
          }
          return;
        }

        const frames = this.fbankExtractor.acceptWaveform(pcm16k);
        if (frames.length > 0) {
          this.fbankQueue.push(...frames);
          this.processPendingFbankFrames();
        }
      };

      const silent = this.audioCtx.createGain();
      silent.gain.value = 0;
      this.silentGain = silent;
      source.connect(this.scriptProcessor);
      this.scriptProcessor.connect(silent);
      silent.connect(this.audioCtx.destination);

      this.isListening = true;
      const isSuspended = this.audioCtx.state === "suspended";
      if (isSuspended) {
        this.registerAudioUnlockOnGesture();
      }
      this.updateState({
        status: "listening",
        micLevel: 0,
        audioSuspended: isSuspended,
        statusText: isSuspended
          ? "麦克风已就绪，请点击页面任意位置激活监听"
          : `正在本地监听唤醒词 (${this.wakeWords[0] || "你好小智"}...)`,
      });
      return true;
    } catch (err: any) {
      if (this.isDestroyed) return false;
      this.onLog?.(`启动语音唤醒麦克风监听失败: ${err.message}`, "warning");
      this.updateState({
        status: "ready",
        statusText: "模型已就绪 (等待麦克风授权)",
      });
      return false;
    }
  }

  private async processPendingFbankFrames() {
    if (
      this.isInferring ||
      this.isDestroyed ||
      !this.encoderSession ||
      !this.ort
    ) {
      return;
    }
    // Zipformer2 streaming chunk takes 45 frames with stride 32
    if (this.fbankQueue.length < 45) return;

    this.isInferring = true;
    try {
      while (
        this.fbankQueue.length >= 45 &&
        (this.isListening || this.isPausedForCall) &&
        !this.isDestroyed
      ) {
        const chunkFrames = this.fbankQueue.slice(0, 45);
        this.fbankQueue = this.fbankQueue.slice(32);

        const xData = new Float32Array(45 * 80);
        for (let t = 0; t < 45; t++) {
          xData.set(chunkFrames[t], t * 80);
        }

        const feeds: Record<string, any> = {
          x: new this.ort.Tensor("float32", xData, [1, 45, 80]),
          ...this.encoderStates,
        };

        const encOut = await this.encoderSession.run(feeds);
        if (this.isDestroyed) break;

        const encoderOutTensor = encOut["encoder_out"];
        for (const key of Object.keys(this.encoderStates)) {
          const outKey = `new_${key}`;
          if (encOut[outKey]) {
            this.encoderStates[key] = encOut[outKey];
          }
        }

        if (!encoderOutTensor) continue;
        const dims = encoderOutTensor.dims; // [1, T_out, 320]
        const tOut = dims[1] || 0;
        const encFloat = encoderOutTensor.data as Float32Array;

        for (let t = 0; t < tOut; t++) {
          const frameVec = encFloat.slice(t * 320, (t + 1) * 320);
          const ctxKey = `${this.contextTokens[0]}_${this.contextTokens[1]}`;
          if (this.cachedContextKey !== ctxKey || !this.cachedDecoderOut) {
            const decOut = await this.decoderSession.run({
              y: new this.ort.Tensor(
                "int64",
                BigInt64Array.from([
                  BigInt(this.contextTokens[0]),
                  BigInt(this.contextTokens[1]),
                ]),
                [1, 2]
              ),
            });
            this.cachedContextKey = ctxKey;
            this.cachedDecoderOut = decOut["decoder_out"];
          }
          const joinerOut = await this.joinerSession.run({
            encoder_out: new this.ort.Tensor("float32", frameVec, [1, 320]),
            decoder_out: this.cachedDecoderOut,
          });

          const logits = joinerOut["logit"].data as Float32Array;
          let maxId = 0;
          let maxVal = logits[0];
          for (let i = 1; i < logits.length; i++) {
            if (logits[i] > maxVal) {
              maxVal = logits[i];
              maxId = i;
            }
          }

          // 0 is <blk>, 1 is <sos/eos>, 2 is <unk>
          if (maxId > 2) {
            this.contextTokens = [this.contextTokens[1], maxId];
            const tokenStr = this.idToToken.get(maxId);
            if (tokenStr) {
              this.recentDecodedTokens.push(tokenStr);
              if (this.recentDecodedTokens.length > 24) {
                this.recentDecodedTokens.shift();
              }
              this.checkDecodedTokensForWakeword();
            }
          }
        }
      }
    } catch (err: any) {
      console.warn("[WakewordEngine] ONNX inference error, resetting state:", err);
      this.onLog?.(
        `离线唤醒推理异常已自动重置: ${err?.message || String(err)}`,
        "warning"
      );
      // Reset state if stream inference hiccups
      this.initEncoderStates();
    } finally {
      this.isInferring = false;
    }
  }

  private registerAudioUnlockOnGesture() {
    this.clearAudioUnlockListener();
    const unlock = async () => {
      if (!this.audioCtx || this.isDestroyed) {
        this.clearAudioUnlockListener();
        return;
      }
      if (this.audioCtx.state === "suspended") {
        try {
          await this.audioCtx.resume();
        } catch {
          return;
        }
      }
      if (this.audioCtx.state === "running") {
        this.clearAudioUnlockListener();
        if (this.isListening) {
          this.updateState({
            audioSuspended: false,
            statusText: `正在本地监听唤醒词 (${this.wakeWords[0] || "你好小智"}...)`,
          });
        }
      }
    };
    window.addEventListener("pointerdown", unlock, { passive: true });
    window.addEventListener("keydown", unlock, { passive: true });
    this.unlockGestureCleanup = () => {
      window.removeEventListener("pointerdown", unlock);
      window.removeEventListener("keydown", unlock);
    };
  }

  private clearAudioUnlockListener() {
    if (this.unlockGestureCleanup) {
      this.unlockGestureCleanup();
      this.unlockGestureCleanup = null;
    }
  }

  private checkDecodedTokensForWakeword() {
    if (this.recentDecodedTokens.length === 0) return;
    const normalizedRecent = this.recentDecodedTokens.map(normalizePinyinToken);
    const joinedNormalized = normalizedRecent.join(" ");

    for (const item of this.keywordTokenPatterns) {
      if (item.normalizedTokens.length === 0) continue;
      const target = item.normalizedTokens;
      const targetStr = target.join(" ");

      let matched = joinedNormalized.includes(targetStr);
      if (!matched && target.length >= 6 && normalizedRecent.length >= target.length - 1) {
        // 允许 8 音素唤醒词存在至多 1 个音素轻微误差（如三声变调/轻音/平翘舌偏差）
        const minWin = Math.max(1, target.length - 1);
        const maxWin = Math.min(normalizedRecent.length, target.length + 1);
        for (let win = minWin; win <= maxWin; win++) {
          const tail = normalizedRecent.slice(normalizedRecent.length - win);
          if (tokenEditDistance(tail, target) <= 1) {
            matched = true;
            break;
          }
        }
      }

      if (matched) {
        this.recentDecodedTokens = [];
        this.initEncoderStates();
        this.triggerDetected(item.word);
        return;
      }
    }
  }

  private triggerDetected(word: string) {
    const now = Date.now();
    if (now - this.lastTriggerTime < 3000) return;
    this.lastTriggerTime = now;

    const timeStr = new Date().toLocaleTimeString("zh-CN", { hour12: false });
    this.updateState({
      lastDetectedWord: word,
      lastDetectedTime: timeStr,
    });
    this.onLog?.(`检测到本地语音唤醒词: “${word}”`, "success");
    this.onWakewordDetected?.(word);
  }

  pauseForActiveCall() {
    this.isPausedForCall = true;
    this.stopMicCaptureOnly();
    if (this.enabled) {
      this.updateState({
        status: "paused_in_call",
        statusText: "通话进行中 (挂断后自动恢复唤醒监听)",
      });
    }
  }

  async resumeAfterCall() {
    this.isPausedForCall = false;
    if (this.enabled) {
      await this.startListening();
    }
  }

  private stopMicCaptureOnly() {
    this.isListening = false;
    this.clearAudioUnlockListener();
    this.preRollChunks = [];
    if (this.micSource) {
      try {
        this.micSource.disconnect();
      } catch {
        // Ignore
      }
      this.micSource = null;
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
    if (this.silentGain) {
      try {
        this.silentGain.disconnect();
      } catch {
        // Ignore
      }
      this.silentGain = null;
    }
    if (this.audioCtx) {
      try {
        this.audioCtx.close();
      } catch {
        // Ignore
      }
      this.audioCtx = null;
    }
    if (this.micStream) {
      this.micStream.getTracks().forEach((t) => t.stop());
      this.micStream = null;
    }
  }

  stopListening() {
    this.stopMicCaptureOnly();
    this.updateState({
      status: this.enabled ? "ready" : "disabled",
      statusText: this.enabled
        ? "离线模型已就绪 (监听已暂停)"
        : "离线语音唤醒已禁用",
    });
  }

  async applyConfig(enabled: boolean) {
    this.enabled = enabled;
    this.wakeWords = ["你好小智"];
    saveStoredWakewordConfig(this.enabled);
    this.rebuildKeywordPatterns();

    if (!this.enabled) {
      this.stopListening();
    } else if (!this.isPausedForCall) {
      this.stopMicCaptureOnly();
      await this.startListening();
    }
  }

  destroy() {
    this.isDestroyed = true;
    this.stopMicCaptureOnly();
  }
}

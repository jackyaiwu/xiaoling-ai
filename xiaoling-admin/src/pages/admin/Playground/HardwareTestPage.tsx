import { useState, useEffect, useRef, useCallback } from "react";
import PageMeta from "../../../components/common/PageMeta";
import { deviceService } from "../../../services/deviceService";
import {
  aiService,
  AgentItem,
  pickActiveAgents,
  pickDefaultAgentId,
} from "../../../services/aiService";
import { dictService, DictItem } from "../../../services/dictService";
import { getErrorMessage } from "../../../services/apiClient";
import { useFeedback } from "../../../hooks/useFeedback";
import {
  HardwareAudioController,
  AudioBufferStats,
} from "./core/opusAudio";
import {
  DEFAULT_MCP_TOOLS,
  executeSimulatedMcpTool,
} from "./core/mcpSimulator";
import {
  Esp32DeviceConfig,
  resolveDefaultOtaUrl,
  normalizeOtaUrl,
  getActivateUrl,
  checkActivationStatus,
  sendOtaDiscovery,
  resolveWsUrlFromOta,
  EMOTION_EMOJI_MAP,
} from "./core/esp32Protocol";
import {
  BrowserWakewordEngine,
  WakewordModelState,
  loadStoredWakewordConfig,
} from "./core/wakewordEngine";
import { useCameraPreview } from "./hooks/useCameraPreview";
import DeviceGatewayCard from "./components/DeviceGatewayCard";
import WakewordCard from "./components/WakewordCard";
import VoiceConsolePanel from "./components/VoiceConsolePanel";
import { ChatMessageItem, PlaygroundConnState } from "./types";

export default function HardwareTestPage() {
  // 1. 智能体与字典数据
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [clientDicts, setClientDicts] = useState<DictItem[]>([]);

  // 2. 虚拟 ESP32 设备配置
  const [otaUrl, setOtaUrl] = useState<string>(() => resolveDefaultOtaUrl());
  const [deviceMac, setDeviceMac] = useState<string>(
    () => localStorage.getItem("voiceai_admin_esp32_mac") || "AA:BB:CC:DD:EE:FF",
  );
  const [clientId, setClientId] = useState<string>(
    () => localStorage.getItem("voiceai_admin_esp32_client_id") || "Public",
  );
  const [deviceName, setDeviceName] = useState<string>(
    () =>
      localStorage.getItem("voiceai_admin_esp32_device_name") || "ESP32-S3-BOX-3",
  );
  const [assignedWsUrl, setAssignedWsUrl] = useState<string>("");
  const [assignedVisionUrl, setAssignedVisionUrl] = useState<string>("");
  const [visionToken, setVisionToken] = useState<string>("");

  // 3. 连接与会话状态
  const [connState, setConnState] = useState<PlaygroundConnState>("disconnected");
  const [activationCode, setActivationCode] = useState<string | null>(null);
  const [selfBindAgentId, setSelfBindAgentId] = useState<string>("");
  const [isSelfBinding, setIsSelfBinding] = useState(false);

  const [sessionId, setSessionId] = useState<string>("");
  const [isRemoteSpeaking, setIsRemoteSpeaking] = useState(false);
  const [sessionEmotion, setSessionEmotion] = useState<{
    emotion: string;
    emoji: string;
  } | null>(null);
  const [audioStats, setAudioStats] = useState<AudioBufferStats>({
    pendingDecode: 0,
    pendingPlay: 0,
    totalPending: 0,
    txFrames: 0,
    rxFrames: 0,
  });

  // 4. 离线语音唤醒状态
  const initialWakeEnabledRef = useRef<boolean>(
    loadStoredWakewordConfig().enabled,
  );
  const [wakewordEnabled, setWakewordEnabled] = useState<boolean>(
    initialWakeEnabledRef.current,
  );
  const [wakewordState, setWakewordState] = useState<WakewordModelState>({
    status: "idle",
    progress: 0,
    cachedInIndexedDB: false,
    totalBytes: 0,
    statusText: "正在准备离线唤醒引擎...",
  });

  // 5. 实时语音对话流与提示横幅
  const [chatMessages, setChatMessages] = useState<ChatMessageItem[]>([]);
  const [, setFeedback] = useFeedback();

  // Refs for runtime instances
  const wsRef = useRef<WebSocket | null>(null);
  const cancelConnectRef = useRef<boolean>(false);
  const visionConfigRef = useRef<{ url: string; token: string } | null>(null);
  const deviceConfigRef = useRef<Esp32DeviceConfig>({
    otaUrl,
    deviceMac,
    clientId,
    deviceName,
  });

  const audioCtrlRef = useRef<HardwareAudioController | null>(null);
  const wakewordEngineRef = useRef<BrowserWakewordEngine | null>(null);
  const visualizerCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const chatScrollRef = useRef<HTMLDivElement | null>(null);
  const handleConnectRef = useRef<
    ((triggerWord?: string) => Promise<void>) | null
  >(null);

  useEffect(() => {
    deviceConfigRef.current = { otaUrl, deviceMac, clientId, deviceName };
    localStorage.setItem("voiceai_admin_esp32_ota_url", otaUrl);
    localStorage.setItem("voiceai_admin_esp32_mac", deviceMac);
    localStorage.setItem("voiceai_admin_esp32_client_id", clientId);
    localStorage.setItem("voiceai_admin_esp32_device_name", deviceName);
  }, [otaUrl, deviceMac, clientId, deviceName]);

  useEffect(() => {
    if (chatScrollRef.current) {
      chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
    }
  }, [chatMessages]);

  const appendChatMessage = useCallback(
    (item: Omit<ChatMessageItem, "id" | "time">) => {
      const time = new Date().toLocaleTimeString("zh-CN", { hour12: false });
      setChatMessages((prev) => [
        ...prev,
        {
          ...item,
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          time,
        },
      ]);
    },
    [],
  );

  // 摄像头与视觉抓拍 Hook
  const {
    isCameraActive,
    facingMode,
    videoRef,
    handleToggleCamera,
    handleSwitchCameraFacing,
    takePhotoAndAnalyze,
  } = useCameraPreview({
    assignedVisionUrl,
    visionConfigRef,
    deviceConfigRef,
    appendChatMessage,
    setFeedback,
  });

  // 加载管理后台智能体和客户端字典
  const fetchAdminMetadata = useCallback(async () => {
    try {
      const [agentRes, dictRes] = await Promise.all([
        aiService.listAgents({ page: 1, size: 200 }),
        dictService.listDictItems({
          type: "device_client_id",
          activeOnly: true,
          page: 1,
          size: 200,
        }),
      ]);
      const agentList = pickActiveAgents(agentRes.items || []);
      setAgents(agentList);
      const defaultId = pickDefaultAgentId(agentList);
      if (defaultId !== "") {
        setSelfBindAgentId(defaultId);
      }
      setClientDicts(dictRes.items || []);
    } catch {
      // Ignore metadata fetch errors if non-superadmin
    }
  }, []);

  useEffect(() => {
    fetchAdminMetadata();
  }, [fetchAdminMetadata]);

  // 绘制麦克风实时频谱波形
  const drawVisualizer = useCallback((dataArray: Uint8Array) => {
    const canvas = visualizerCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const barCount = 32;
    const step = Math.max(1, Math.floor(dataArray.length / barCount));
    const gap = 3;
    const barWidth = (w - gap * (barCount - 1)) / barCount;

    for (let i = 0; i < barCount; i++) {
      const val = dataArray[i * step] || 0;
      const ratio = val / 255;
      const barHeight = Math.max(3, ratio * (h - 4));
      const x = i * (barWidth + gap);
      const y = (h - barHeight) / 2;

      ctx.fillStyle =
        ratio > 0.5 ? "#10b981" : ratio > 0.15 ? "#3b82f6" : "#94a3b8";
      ctx.beginPath();
      ctx.roundRect(x, y, barWidth, barHeight, 2);
      ctx.fill();
    }
  }, []);

  // 初始化 Opus 音视频控制器与本地语音唤醒引擎
  useEffect(() => {
    const audioCtrl = new HardwareAudioController();
    audioCtrl.onVisualizerUpdate = drawVisualizer;
    audioCtrl.onMicError = (errMsg) => {
      setFeedback({
        variant: "error",
        title: "麦克风开启失败",
        message: errMsg,
      });
      appendChatMessage({
        role: "system",
        text: `⚠️ 麦克风启动失败：${errMsg}`,
      });
    };
    audioCtrl.init();
    audioCtrlRef.current = audioCtrl;

    drawVisualizer(new Uint8Array(64));

    const wakeEngine = new BrowserWakewordEngine({
      onStateChange: (st) => setWakewordState(st),
      onWakewordDetected: (word) => {
        appendChatMessage({
          role: "system",
          text: `⚡ 本地离线唤醒模型识别到唤醒词：“${word}”，自动触发硬件连接与聆听`,
        });
        if (handleConnectRef.current) {
          handleConnectRef.current(word);
        }
      },
      onLog: (msg, level) => {
        if (level === "error" || level === "warning") {
          console.warn("[WakewordEngine]", msg);
        }
      },
    });
    wakewordEngineRef.current = wakeEngine;

    wakeEngine.ensureModelLoaded().then(() => {
      if (initialWakeEnabledRef.current) {
        wakeEngine.startListening();
      }
    });

    const statsInterval = window.setInterval(() => {
      if (audioCtrlRef.current) {
        setAudioStats(audioCtrlRef.current.getAudioStats());
      }
    }, 250);

    return () => {
      window.clearInterval(statsInterval);
      cancelConnectRef.current = true;
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      audioCtrl.destroy();
      wakeEngine.destroy();
    };
  }, [appendChatMessage, drawVisualizer, setFeedback]);

  // ==================== WebSocket 协议报文收发处理 ====================
  const sendWsJson = useCallback((payload: Record<string, any>) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify(payload));
    return true;
  }, []);

  const handleInboundMcp = useCallback(
    async (message: any) => {
      const payload = message.payload || {};
      const method = payload.method;

      if (method === "initialize") {
        const visionCfg = payload?.params?.capabilities?.vision;
        if (visionCfg && visionCfg.url) {
          visionConfigRef.current = {
            url: visionCfg.url,
            token: visionCfg.token || "",
          };
          setAssignedVisionUrl(visionCfg.url);
          setVisionToken(visionCfg.token || "");
        }
        sendWsJson({
          session_id: message.session_id || "",
          type: "mcp",
          payload: {
            jsonrpc: "2.0",
            id: payload.id,
            result: {
              protocolVersion: "2024-11-05",
              capabilities: { tools: {} },
              serverInfo: {
                name: "voiceai-admin-esp32-simulator",
                version: "2.1.0",
              },
            },
          },
        });
      } else if (method === "tools/list") {
        const tools = DEFAULT_MCP_TOOLS.map((t) => ({
          name: t.name,
          description: t.description,
          inputSchema: t.inputSchema,
        }));
        sendWsJson({
          session_id: message.session_id || "",
          type: "mcp",
          payload: {
            jsonrpc: "2.0",
            id: payload.id,
            result: { tools },
          },
        });
      } else if (method === "tools/call") {
        const toolName = payload.params?.name;
        const toolArgs = payload.params?.arguments;
        appendChatMessage({
          role: "mcp",
          text: `🔧 服务端调用端侧硬件工具: ${toolName}`,
          meta: { arguments: toolArgs },
        });

        try {
          const result = await executeSimulatedMcpTool(
            DEFAULT_MCP_TOOLS,
            toolName,
            toolArgs,
            takePhotoAndAnalyze,
          );
          sendWsJson({
            session_id: message.session_id || "",
            type: "mcp",
            payload: {
              jsonrpc: "2.0",
              id: payload.id,
              result: {
                content: [{ type: "text", text: JSON.stringify(result) }],
                isError: false,
              },
            },
          });
          appendChatMessage({
            role: "mcp",
            text: `✅ 端侧工具 ${toolName} 返回结果`,
            meta: result,
          });
        } catch (err: unknown) {
          sendWsJson({
            session_id: message.session_id || "",
            type: "mcp",
            payload: {
              jsonrpc: "2.0",
              id: payload.id,
              error: {
                code: -32603,
                message: getErrorMessage(err, "工具执行异常"),
              },
            },
          });
        }
      }
    },
    [appendChatMessage, sendWsJson, takePhotoAndAnalyze],
  );

  const handleInboundTextMessage = useCallback(
    (message: any, wakeupWordToTrigger: string) => {
      const msgType = String(message.type || "unknown");

      if (msgType === "hello") {
        const sid = message.session_id || "";
        setSessionId(sid);

        sendWsJson({
          session_id: sid,
          type: "listen",
          state: "detect",
          text: wakeupWordToTrigger || "你好小智",
        });
        sendWsJson({
          session_id: sid,
          type: "listen",
          state: "start",
          mode: "auto",
        });

        appendChatMessage({
          role: "system",
          text: `🎉 已与语音网关完成握手 (Session: ${sid})，请直接对着麦克风说话`,
        });

        if (!audioCtrlRef.current?.isRecording) {
          audioCtrlRef.current?.startRecording();
        }
      } else if (msgType === "stt") {
        if (message.text) {
          appendChatMessage({
            role: "user",
            text: message.text,
          });
        }
      } else if (msgType === "tts") {
        if (message.state === "start") {
          setIsRemoteSpeaking(true);
          if (message.session_id) {
            setSessionId(message.session_id);
          }
        } else if (message.state === "sentence_start") {
          let emoji: string | undefined;
          if (message.emotion) {
            const em = String(message.emotion).toLowerCase();
            emoji = EMOTION_EMOJI_MAP[em] || "😐";
            setSessionEmotion({ emotion: em, emoji });
          }
          if (message.text) {
            appendChatMessage({
              role: "ai",
              text: message.text,
              emotion: message.emotion,
              emoji,
            });
          }
        } else if (message.state === "stop") {
          setIsRemoteSpeaking(false);
        }
      } else if (msgType === "mcp") {
        handleInboundMcp(message);
      } else if (msgType === "abort") {
        audioCtrlRef.current?.clearAllAudio();
        setIsRemoteSpeaking(false);
        appendChatMessage({
          role: "system",
          text: "🛑 收到服务端打断指令 (abort)，已立即清空本地 Opus 播放缓冲队列",
        });
      }
    },
    [appendChatMessage, handleInboundMcp, sendWsJson],
  );

  // ==================== OTA 探测、6位码激活轮询与 WebSocket 建连 ====================
  const handleDisconnect = useCallback(() => {
    cancelConnectRef.current = true;
    setActivationCode(null);
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    audioCtrlRef.current?.stopRecording();
    audioCtrlRef.current?.clearAllAudio();
    audioCtrlRef.current?.setWebSocket(null);
    setConnState("disconnected");
    setIsRemoteSpeaking(false);
    setSessionEmotion(null);
    wakewordEngineRef.current?.resumeAfterCall();
  }, []);

  const handleConnect = useCallback(
    async (triggerWakeWord = "你好小智") => {
      if (
        connState === "connecting" ||
        connState === "waiting_activation" ||
        (wsRef.current && wsRef.current.readyState === WebSocket.OPEN)
      ) {
        return;
      }

      if (!deviceMac.trim() || !clientId.trim()) {
        setFeedback({
          variant: "error",
          title: "设备配置不完整",
          message: "请先填写设备 MAC 地址与 Client ID",
        });
        return;
      }

      wakewordEngineRef.current?.pauseForActiveCall();
      await audioCtrlRef.current?.resumeContext();
      audioCtrlRef.current?.resetFrameCounters();
      await audioCtrlRef.current?.startRecording();

      cancelConnectRef.current = false;
      setConnState("connecting");
      setActivationCode(null);

      const cleanOtaUrl = normalizeOtaUrl(otaUrl);
      setOtaUrl(cleanOtaUrl);

      const currentCfg: Esp32DeviceConfig = {
        otaUrl: cleanOtaUrl,
        deviceMac: deviceMac.trim(),
        clientId: clientId.trim(),
        deviceName: deviceName.trim() || "ESP32-S3-BOX-3",
      };

      try {
        let otaResult = await sendOtaDiscovery(cleanOtaUrl, currentCfg);

        if (otaResult.activation && otaResult.activation.code) {
          const code = String(otaResult.activation.code);
          setActivationCode(code);
          setConnState("waiting_activation");
          appendChatMessage({
            role: "system",
            text: `🔑 设备 [${currentCfg.deviceMac}] 尚未绑定，分配 6 位配对码：${code}。你可直接在左侧卡片点击“一键绑定激活”，系统每 2.5 秒自动轮询激活状态...`,
          });

          const activateUrl = getActivateUrl(cleanOtaUrl);
          const startTime = Date.now();
          const timeoutMs = Number(otaResult.activation.timeout_ms) || 300000;
          let activated = false;

          while (!activated && Date.now() - startTime < timeoutMs) {
            if (cancelConnectRef.current) {
              throw new Error("已取消配对激活等待");
            }
            await new Promise((r) => setTimeout(r, 2500));
            if (cancelConnectRef.current) {
              throw new Error("已取消配对激活等待");
            }
            try {
              const status = await checkActivationStatus(activateUrl, currentCfg);
              if (status === 200) {
                activated = true;
                break;
              }
            } catch {
              // Ignore transient network poll error
            }
          }

          if (!activated) {
            throw new Error("设备激活等待超时");
          }

          setActivationCode(null);
          await audioCtrlRef.current?.playSuccessSound();
          appendChatMessage({
            role: "system",
            text: "🎵 设备激活成功！正在刷新设备鉴权令牌并建立 WebSocket 语音主通道...",
          });

          // 激活完成后重新拉取一次 OTA 配置，确保拿到绑定后最新签发的 websocket.token
          otaResult = await sendOtaDiscovery(cleanOtaUrl, currentCfg);
        }

        const wsUrl = resolveWsUrlFromOta(cleanOtaUrl, otaResult, currentCfg);
        setAssignedWsUrl(wsUrl);

        const ws = new WebSocket(wsUrl);
        ws.binaryType = "arraybuffer";
        wsRef.current = ws;
        audioCtrlRef.current?.setWebSocket(ws);

        ws.onopen = () => {
          setConnState("connected");
          sendWsJson({
            type: "hello",
            version: 3,
            transport: "websocket",
            device_id: currentCfg.deviceMac,
            device_name: currentCfg.deviceName,
            device_mac: currentCfg.deviceMac,
            client_id: currentCfg.clientId,
            features: {
              mcp: true,
              emoji: true,
              aec: true,
            },
            audio_params: {
              format: "opus",
              sample_rate: 16000,
              channels: 1,
              frame_duration: 60,
            },
          });
        };

        ws.onmessage = async (event) => {
          if (typeof event.data === "string") {
            try {
              const parsed = JSON.parse(event.data);
              handleInboundTextMessage(parsed, triggerWakeWord);
            } catch {
              const plain = event.data.trim();
              if (plain) {
                appendChatMessage({
                  role: "system",
                  text: `⚠️ 语音网关消息: ${plain}`,
                });
              }
            }
          } else if (event.data instanceof ArrayBuffer) {
            audioCtrlRef.current?.enqueueAudioData(new Uint8Array(event.data));
          } else if (event.data instanceof Blob) {
            const buf = await event.data.arrayBuffer();
            audioCtrlRef.current?.enqueueAudioData(new Uint8Array(buf));
          }
        };

        ws.onclose = () => {
          audioCtrlRef.current?.stopRecording();
          audioCtrlRef.current?.clearAllAudio();
          audioCtrlRef.current?.setWebSocket(null);
          setConnState("disconnected");
          setIsRemoteSpeaking(false);
          setSessionEmotion(null);
          wsRef.current = null;
          wakewordEngineRef.current?.resumeAfterCall();
        };
      } catch (err: unknown) {
        appendChatMessage({
          role: "system",
          text: `⚠️ ${getErrorMessage(err, "连接失败")}`,
        });
        audioCtrlRef.current?.stopRecording();
        setConnState("disconnected");
        setActivationCode(null);
        wakewordEngineRef.current?.resumeAfterCall();
      }
    },
    [
      appendChatMessage,
      clientId,
      connState,
      deviceMac,
      deviceName,
      handleInboundTextMessage,
      otaUrl,
      sendWsJson,
      setFeedback,
    ],
  );

  useEffect(() => {
    handleConnectRef.current = handleConnect;
  }, [handleConnect]);

  const handleQuickSelfBind = async () => {
    if (!activationCode || !selfBindAgentId) {
      setFeedback({
        variant: "error",
        title: "请选择智能体",
        message: "请选择要挂载给该测试设备的 AI 智能体",
      });
      return;
    }
    setIsSelfBinding(true);
    try {
      await deviceService.bindDevice({
        bind_code: activationCode,
        device_id: deviceMac.trim(),
        client_id: clientId.trim(),
        name: `演练场测试设备 (${deviceName.trim() || "ESP32-S3"})`,
        agent_id: selfBindAgentId,
      });
      setFeedback({
        variant: "success",
        title: "一键自激活绑定成功",
        message: `设备 [${deviceMac}] 已成功绑定智能体，OTA 轮询即将自动完成握手！`,
      });
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "绑定失败",
        message: getErrorMessage(err, "请确认验证码是否有效"),
      });
    } finally {
      setIsSelfBinding(false);
    }
  };

  const handleToggleWakewordEnabled = async (enabled: boolean) => {
    setWakewordEnabled(enabled);
    await wakewordEngineRef.current?.applyConfig(enabled);
  };

  return (
    <>
      <PageMeta
        title="硬件测试 | 小灵"
        description="ESP32 硬件全协议仿真测试台：OTA 上电探测、6位码激活、Opus 全双工实时语音对话与浏览器本地离线唤醒模型"
      />

      <div className="space-y-5">
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
          <div className="xl:col-span-4 space-y-5">
            <DeviceGatewayCard
              connState={connState}
              activationCode={activationCode}
              agents={agents}
              selfBindAgentId={selfBindAgentId}
              onChangeSelfBindAgentId={setSelfBindAgentId}
              isSelfBinding={isSelfBinding}
              onQuickSelfBind={handleQuickSelfBind}
              deviceMac={deviceMac}
              onChangeDeviceMac={setDeviceMac}
              clientId={clientId}
              onChangeClientId={setClientId}
              clientDicts={clientDicts}
              deviceName={deviceName}
              onChangeDeviceName={setDeviceName}
              otaUrl={otaUrl}
              onChangeOtaUrl={setOtaUrl}
              assignedWsUrl={assignedWsUrl}
              assignedVisionUrl={assignedVisionUrl}
              visionToken={visionToken}
            />

            <WakewordCard
              wakewordState={wakewordState}
              wakewordEnabled={wakewordEnabled}
              onToggleWakewordEnabled={handleToggleWakewordEnabled}
              onReloadModel={() =>
                wakewordEngineRef.current?.ensureModelLoaded(true)
              }
            />
          </div>

          <VoiceConsolePanel
            connState={connState}
            isRemoteSpeaking={isRemoteSpeaking}
            activationCode={activationCode}
            sessionEmotion={sessionEmotion}
            sessionId={sessionId}
            onConnect={handleConnect}
            onDisconnect={handleDisconnect}
            isCameraActive={isCameraActive}
            facingMode={facingMode}
            videoRef={videoRef}
            onToggleCamera={handleToggleCamera}
            onSwitchCameraFacing={handleSwitchCameraFacing}
            visualizerCanvasRef={visualizerCanvasRef}
            audioStats={audioStats}
            chatMessages={chatMessages}
            onClearMessages={() => setChatMessages([])}
            chatScrollRef={chatScrollRef}
          />
        </div>
      </div>
    </>
  );
}

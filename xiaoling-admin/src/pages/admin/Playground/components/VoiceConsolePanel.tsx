import { RefObject } from "react";
import Button from "../../../../components/ui/button/Button";
import { AudioBufferStats } from "../core/opusAudio";
import { ChatMessageItem, PlaygroundConnState } from "../types";

function getConsoleStatusMeta(
  connState: PlaygroundConnState,
  isRemoteSpeaking: boolean,
  activationCode: string | null,
): { dotClass: string; label: string } {
  if (connState === "connected") {
    return isRemoteSpeaking
      ? { dotClass: "bg-brand-500 animate-ping", label: "AI 语音播报中 (TTS)" }
      : { dotClass: "bg-emerald-500 animate-pulse", label: "在线聆听中" };
  }
  if (connState === "waiting_activation") {
    return {
      dotClass: "bg-amber-500 animate-ping",
      label: `等待配对绑定 [${activationCode}]`,
    };
  }
  if (connState === "connecting") {
    return { dotClass: "bg-gray-400", label: "正在握手..." };
  }
  return { dotClass: "bg-gray-400", label: "设备待机" };
}

interface VoiceConsolePanelProps {
  connState: PlaygroundConnState;
  isRemoteSpeaking: boolean;
  activationCode: string | null;
  sessionEmotion: { emotion: string; emoji: string } | null;
  sessionId: string;
  onConnect: (triggerWord?: string) => void;
  onDisconnect: () => void;
  isCameraActive: boolean;
  facingMode: "user" | "environment";
  videoRef: RefObject<HTMLVideoElement | null>;
  onToggleCamera: () => void;
  onSwitchCameraFacing: () => void;
  visualizerCanvasRef: RefObject<HTMLCanvasElement | null>;
  audioStats: AudioBufferStats;
  chatMessages: ChatMessageItem[];
  onClearMessages: () => void;
  chatScrollRef: RefObject<HTMLDivElement | null>;
}

export default function VoiceConsolePanel({
  connState,
  isRemoteSpeaking,
  activationCode,
  sessionEmotion,
  sessionId,
  onConnect,
  onDisconnect,
  isCameraActive,
  facingMode,
  videoRef,
  onToggleCamera,
  onSwitchCameraFacing,
  visualizerCanvasRef,
  audioStats,
  chatMessages,
  onClearMessages,
  chatScrollRef,
}: VoiceConsolePanelProps) {
  const statusMeta = getConsoleStatusMeta(
    connState,
    isRemoteSpeaking,
    activationCode,
  );

  return (
    <div className="xl:col-span-8 space-y-5">
      {/* 顶部主控仪表面板 */}
      <div className="rounded-2xl border border-gray-200 bg-white p-5 dark:border-gray-800 dark:bg-white/[0.03] space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-gray-50 dark:bg-gray-800 border border-gray-200/70 dark:border-gray-700">
              <span className={`w-2.5 h-2.5 rounded-full ${statusMeta.dotClass}`} />
              <span className="text-[13px] font-semibold text-gray-800 dark:text-white">
                {statusMeta.label}
              </span>
            </div>

            {sessionEmotion && (
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200/70 dark:border-amber-800 text-[12.5px] font-medium text-amber-700 dark:text-amber-300">
                <span>{sessionEmotion.emoji}</span>
                <span className="font-mono">{sessionEmotion.emotion}</span>
              </div>
            )}

            {sessionId && (
              <span className="hidden sm:inline-block font-mono text-[11.5px] text-gray-400">
                Session: {sessionId.slice(0, 8)}...
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {connState === "disconnected" ? (
              <button
                type="button"
                onClick={() => onConnect("你好小智")}
                className="h-9 px-4 inline-flex items-center justify-center rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-medium transition cursor-pointer shadow-xs"
              >
                📞 拨号连接
              </button>
            ) : (
              <button
                type="button"
                onClick={onDisconnect}
                className="h-9 px-4 inline-flex items-center justify-center rounded-xl bg-red-600 hover:bg-red-700 text-white text-[13px] font-medium transition cursor-pointer shadow-xs"
              >
                挂断断开
              </button>
            )}

            <button
              type="button"
              onClick={onToggleCamera}
              className={`h-9 px-3.5 inline-flex items-center justify-center rounded-xl border text-[13px] font-medium transition cursor-pointer ${
                isCameraActive
                  ? "border-brand-500 text-brand-600 bg-brand-50/50 dark:bg-brand-950/30 dark:text-brand-400"
                  : "border-gray-300 bg-white text-gray-700 hover:bg-gray-50 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300"
              }`}
            >
              {isCameraActive ? "📷 关闭摄像头" : "📷 摄像头"}
            </button>
          </div>
        </div>

        {/* 麦克风实时频谱波形条 + Opus 帧统计栏 */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-3.5 py-2.5 rounded-xl bg-gray-50 dark:bg-gray-900/60 border border-gray-100 dark:border-gray-800">
          <div className="flex items-center gap-3">
            <span className="text-[12px] font-medium text-gray-500 dark:text-gray-400 shrink-0">
              16kHz/60ms 拾音频谱:
            </span>
            <canvas
              ref={visualizerCanvasRef}
              width={220}
              height={26}
              className="rounded bg-white dark:bg-gray-800 border border-gray-200/60 dark:border-gray-700 px-1"
            />
          </div>

          <div className="flex items-center gap-4 text-[12px] font-mono text-gray-500 dark:text-gray-400">
            <span>
              上行 Opus:{" "}
              <strong className="text-gray-800 dark:text-gray-200">
                {audioStats.txFrames}
              </strong>{" "}
              帧
            </span>
            <span>
              下行 Opus:{" "}
              <strong className="text-gray-800 dark:text-gray-200">
                {audioStats.rxFrames}
              </strong>{" "}
              帧
            </span>
            <span>
              播放缓冲:{" "}
              <strong className="text-brand-600 dark:text-brand-400">
                {audioStats.totalPending}
              </strong>{" "}
              包
            </span>
          </div>
        </div>

        {/* 摄像头实时预览面板 */}
        {isCameraActive && (
          <div className="flex flex-col sm:flex-row items-center justify-between gap-4 p-3.5 rounded-xl bg-gray-900 text-white">
            <div className="flex items-center gap-3">
              <video
                ref={videoRef}
                autoPlay
                playsInline
                muted
                className="w-36 h-27 rounded-lg object-cover border border-gray-700 bg-black"
                style={{
                  transform: facingMode === "user" ? "scaleX(-1)" : "none",
                }}
              />
              <div className="space-y-1">
                <div className="text-[13px] font-semibold">
                  ESP32 摄像头视觉多模态仿真
                </div>
                <p className="text-[12px] text-gray-400 max-w-sm">
                  在语音对话中对小灵说“看看前面有什么”会自动触发{" "}
                  <code className="text-brand-300">self_camera_take_photo</code>{" "}
                  抓拍并上报视觉理解。
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Button
                type="button"
                variant="outline"
                onClick={onSwitchCameraFacing}
                className="text-[12px] px-3 py-1.5 rounded-lg bg-gray-800 border-gray-700 text-gray-200 hover:bg-gray-700 cursor-pointer"
              >
                🔄 切换镜头
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* 实时语音对话流面板 */}
      <div className="rounded-2xl border border-gray-200 bg-white dark:border-gray-800 dark:bg-white/[0.03] overflow-hidden flex flex-col h-[560px]">
        <div className="flex items-center justify-between px-5 py-3 border-b border-gray-100 dark:border-gray-800 bg-gray-50/50 dark:bg-gray-900/40">
          <div className="text-[13.5px] font-semibold text-gray-800 dark:text-white">
            💬 实时语音对话流 ({chatMessages.length})
          </div>

          <button
            type="button"
            onClick={onClearMessages}
            className="text-[12px] text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 cursor-pointer"
          >
            清空对话记录
          </button>
        </div>

        <div
          ref={chatScrollRef}
          className="flex-1 overflow-y-auto p-5 space-y-3.5"
        >
          {chatMessages.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-center text-gray-400 space-y-2">
              <div className="w-12 h-12 rounded-2xl bg-gray-100 dark:bg-gray-800 flex items-center justify-center text-xl">
                🎙️
              </div>
              <p className="text-[13px] font-medium text-gray-600 dark:text-gray-300">
                ESP32 纯语音交互测试台已就绪
              </p>
              <p className="text-[12px] text-gray-400 max-w-md">
                与真实 ESP32 硬件完全一致：直接说出唤醒词（如“你好小智”）或点击上方「📞 拨号连接」即可开启全程纯语音对话；AI 播报期间说出唤醒词可随时语音打断。
              </p>
            </div>
          ) : (
            chatMessages.map((msg) => {
              if (msg.role === "system") {
                return (
                  <div key={msg.id} className="flex justify-center my-1">
                    <span className="px-3 py-1 rounded-full bg-gray-100 dark:bg-gray-800 text-gray-600 dark:text-gray-300 text-[12px]">
                      <span className="font-mono text-gray-400 mr-1.5">
                        {msg.time}
                      </span>
                      {msg.text}
                    </span>
                  </div>
                );
              }

              if (msg.role === "mcp" || msg.role === "vision") {
                return (
                  <div
                    key={msg.id}
                    className="p-3.5 rounded-xl bg-indigo-50/60 dark:bg-indigo-950/30 border border-indigo-200/70 dark:border-indigo-800/60 space-y-2"
                  >
                    <div className="flex items-center justify-between text-[12.5px] font-semibold text-indigo-800 dark:text-indigo-300">
                      <span>{msg.text}</span>
                      <span className="font-mono text-[11px] text-indigo-400">
                        {msg.time}
                      </span>
                    </div>
                    {msg.photoDataUrl && (
                      <img
                        src={msg.photoDataUrl}
                        alt="Camera Capture"
                        className="w-40 rounded-lg border border-indigo-200 dark:border-indigo-800"
                      />
                    )}
                    {msg.meta && (
                      <pre className="p-2 rounded-lg bg-white/80 dark:bg-gray-900/80 font-mono text-[11.5px] text-gray-700 dark:text-gray-300 overflow-x-auto">
                        {JSON.stringify(msg.meta, null, 2)}
                      </pre>
                    )}
                  </div>
                );
              }

              const isUser = msg.role === "user";
              return (
                <div
                  key={msg.id}
                  className={`flex flex-col ${
                    isUser ? "items-end" : "items-start"
                  }`}
                >
                  <div className="flex items-center gap-1.5 mb-1 px-1">
                    <span className="text-[11px] font-medium text-gray-400">
                      {isUser ? "用户 (STT 语音识别)" : "AI 小灵 (TTS 语音合成)"}
                    </span>
                    <span className="font-mono text-[11px] text-gray-400">
                      {msg.time}
                    </span>
                    {msg.emotion && (
                      <span className="px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/50 text-amber-600 dark:text-amber-400 text-[11px] font-mono">
                        {msg.emoji} {msg.emotion}
                      </span>
                    )}
                  </div>
                  <div
                    className={`max-w-[80%] px-4 py-2.5 rounded-2xl text-[13px] leading-relaxed ${
                      isUser
                        ? "bg-brand-500 text-white rounded-br-xs"
                        : "bg-gray-100 dark:bg-gray-800 text-gray-800 dark:text-gray-100 rounded-bl-xs"
                    }`}
                  >
                    {msg.text}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}

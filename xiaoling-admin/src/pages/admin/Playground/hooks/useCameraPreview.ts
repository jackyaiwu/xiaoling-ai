import { useState, useRef, useCallback, useEffect, MutableRefObject } from "react";
import { Esp32DeviceConfig, normalizeOtaUrl } from "../core/esp32Protocol";
import { getErrorMessage } from "../../../../services/apiClient";
import { FeedbackMessage } from "../../../../hooks/useFeedback";
import { ChatMessageItem } from "../types";

function dataURItoBlob(dataURI: string): Blob {
  const byteString = atob(dataURI.split(",")[1]);
  const mimeString = dataURI.split(",")[0].split(":")[1].split(";")[0];
  const ab = new ArrayBuffer(byteString.length);
  const ia = new Uint8Array(ab);
  for (let i = 0; i < byteString.length; i++) {
    ia[i] = byteString.charCodeAt(i);
  }
  return new Blob([ab], { type: mimeString });
}

interface UseCameraPreviewOptions {
  assignedVisionUrl: string;
  visionConfigRef: MutableRefObject<{ url: string; token: string } | null>;
  deviceConfigRef: MutableRefObject<Esp32DeviceConfig>;
  appendChatMessage: (item: Omit<ChatMessageItem, "id" | "time">) => void;
  setFeedback: (msg: FeedbackMessage | null) => void;
}

export function useCameraPreview({
  assignedVisionUrl,
  visionConfigRef,
  deviceConfigRef,
  appendChatMessage,
  setFeedback,
}: UseCameraPreviewOptions) {
  const [isCameraActive, setIsCameraActive] = useState(false);
  const [facingMode, setFacingMode] = useState<"user" | "environment">("user");
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const cameraStreamRef = useRef<MediaStream | null>(null);

  const stopCamera = useCallback(() => {
    if (cameraStreamRef.current) {
      cameraStreamRef.current.getTracks().forEach((t) => t.stop());
      cameraStreamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setIsCameraActive(false);
  }, []);

  useEffect(() => {
    return () => {
      if (cameraStreamRef.current) {
        cameraStreamRef.current.getTracks().forEach((t) => t.stop());
        cameraStreamRef.current = null;
      }
    };
  }, []);

  const startCamera = useCallback(
    async (targetFacingMode: "user" | "environment" = facingMode) => {
      try {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          setFeedback({
            variant: "error",
            title: "摄像头不可用",
            message: "当前浏览器环境不支持 getUserMedia 视频采集",
          });
          return false;
        }
        if (cameraStreamRef.current) {
          cameraStreamRef.current.getTracks().forEach((t) => t.stop());
        }
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: 320, height: 240, facingMode: targetFacingMode },
          audio: false,
        });
        cameraStreamRef.current = stream;
        setIsCameraActive(true);
        window.setTimeout(() => {
          if (videoRef.current) {
            videoRef.current.srcObject = stream;
          }
        }, 50);
        return true;
      } catch (err: unknown) {
        setFeedback({
          variant: "error",
          title: "摄像头启动失败",
          message: getErrorMessage(err, "请检查浏览器摄像头权限"),
        });
        setIsCameraActive(false);
        return false;
      }
    },
    [facingMode, setFeedback],
  );

  const handleToggleCamera = useCallback(async () => {
    if (isCameraActive) {
      stopCamera();
    } else {
      await startCamera(facingMode);
    }
  }, [facingMode, isCameraActive, startCamera, stopCamera]);

  const handleSwitchCameraFacing = useCallback(async () => {
    const nextMode = facingMode === "user" ? "environment" : "user";
    setFacingMode(nextMode);
    if (isCameraActive) {
      await startCamera(nextMode);
    }
  }, [facingMode, isCameraActive, startCamera]);

  const takePhotoAndAnalyze = useCallback(
    async (question = "描述一下看到的物品"): Promise<any> => {
      const video = videoRef.current;
      if (!video || !isCameraActive || video.readyState < 2) {
        return {
          success: false,
          error: "摄像头未就绪，请先开启摄像头预览",
        };
      }

      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth || 320;
      canvas.height = video.videoHeight || 240;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        return { success: false, error: "Canvas 初始化失败" };
      }
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const photoData = canvas.toDataURL("image/jpeg", 0.85);

      const visionCfg = visionConfigRef.current;
      const cfg = deviceConfigRef.current;

      let targetVisionUrl = visionCfg?.url || assignedVisionUrl;
      if (!targetVisionUrl) {
        try {
          const otaParsed = new URL(normalizeOtaUrl(cfg.otaUrl));
          targetVisionUrl = `${otaParsed.origin}/dev/vision`;
        } catch {
          targetVisionUrl = "/dev/vision";
        }
      }

      try {
        const formData = new FormData();
        formData.append("question", question);
        formData.append("file", dataURItoBlob(photoData), "photo.jpg");

        const headers: Record<string, string> = {
          "Device-Id": cfg.deviceMac,
          "Client-Id": cfg.clientId,
        };
        if (visionCfg?.token) {
          headers["Authorization"] = `Bearer ${visionCfg.token}`;
        }

        const resp = await fetch(targetVisionUrl, {
          method: "POST",
          headers,
          body: formData,
        });

        const analysisResult = await resp.json();

        appendChatMessage({
          role: "vision",
          text: `📷 视觉抓拍分析 (${question})`,
          photoDataUrl: photoData,
          meta: analysisResult,
        });

        return {
          success: true,
          message: question,
          photo_width: canvas.width,
          photo_height: canvas.height,
          vision_analysis: analysisResult,
        };
      } catch (err: unknown) {
        const msg = getErrorMessage(err, "请求异常");
        appendChatMessage({
          role: "vision",
          text: `📷 视觉抓拍完成 (视觉接口返回异常: ${msg})`,
          photoDataUrl: photoData,
        });
        return {
          success: false,
          error: msg,
        };
      }
    },
    [appendChatMessage, assignedVisionUrl, deviceConfigRef, isCameraActive, visionConfigRef],
  );

  return {
    isCameraActive,
    facingMode,
    videoRef,
    handleToggleCamera,
    handleSwitchCameraFacing,
    takePhotoAndAnalyze,
  };
}

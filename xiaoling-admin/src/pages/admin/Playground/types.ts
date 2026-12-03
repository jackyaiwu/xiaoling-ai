export type PlaygroundConnState =
  | "disconnected"
  | "connecting"
  | "waiting_activation"
  | "connected";

export interface ChatMessageItem {
  id: string;
  time: string;
  role: "user" | "ai" | "system" | "mcp" | "vision";
  text: string;
  emotion?: string;
  emoji?: string;
  meta?: any;
  photoDataUrl?: string;
}

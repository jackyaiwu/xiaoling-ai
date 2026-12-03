from typing import AsyncIterator, Dict, Optional, Tuple, Union
from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

MAX_WS_FRAME_BYTES = 65536  # 单帧上限 64KB，拦截超大恶意帧撑爆内存 (SEC-26)


class _RequestProxy:
    """兼容原 websockets.ServerConnection.request.headers / .path 访问方式"""

    def __init__(self, headers: Dict[str, str], path: str):
        self.headers = headers
        self.path = path


class FastAPIWebSocketAdapter:
    """
    将 FastAPI / Starlette WebSocket 包装为兼容原 ConnectionHandler 和所有 Handler 的接口。
    使得全库 40+ 处 `await conn.websocket.send(...)` 与 `async for message in self.websocket:` 零修改运行。
    """

    def __init__(self, ws: WebSocket, headers_override: Optional[Dict[str, str]] = None):
        self._ws = ws
        merged_headers = {k.lower(): v for k, v in ws.headers.items()}
        for k, v in ws.query_params.items():
            if k.lower() in ("device-id", "client-id", "authorization") and k.lower() not in merged_headers:
                merged_headers[k.lower()] = v
        if headers_override:
            for k, v in headers_override.items():
                merged_headers[k.lower()] = v

        query_str = str(ws.url.query)
        full_path = f"{ws.url.path}?{query_str}" if query_str else ws.url.path
        self.request = _RequestProxy(headers=merged_headers, path=full_path)

    @property
    def headers(self) -> Dict[str, str]:
        return self.request.headers

    @property
    def remote_address(self) -> Tuple[str, int]:
        if self._ws.client:
            return (self._ws.client.host, self._ws.client.port)
        return ("127.0.0.1", 0)

    @property
    def closed(self) -> bool:
        return (
            self._ws.client_state != WebSocketState.CONNECTED
            or self._ws.application_state != WebSocketState.CONNECTED
        )

    async def send(self, data: Union[str, bytes, bytearray]) -> None:
        if self.closed:
            return
        if isinstance(data, (bytes, bytearray)):
            await self._ws.send_bytes(bytes(data))
        else:
            await self._ws.send_text(str(data))

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if not self.closed:
            try:
                await self._ws.close(code=code, reason=reason)
            except RuntimeError:
                pass

    def __aiter__(self) -> AsyncIterator[Union[str, bytes]]:
        return self._iter_messages()

    async def _iter_messages(self) -> AsyncIterator[Union[str, bytes]]:
        try:
            while not self.closed:
                message = await self._ws.receive()
                msg_type = message.get("type")
                if msg_type == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    raw_bytes = message["bytes"]
                    if len(raw_bytes) > MAX_WS_FRAME_BYTES:
                        await self.close(code=1009, reason="Frame Too Large")
                        break
                    yield raw_bytes
                elif message.get("text") is not None:
                    raw_text = message["text"]
                    if len(raw_text.encode("utf-8", errors="ignore")) > MAX_WS_FRAME_BYTES:
                        await self.close(code=1009, reason="Frame Too Large")
                        break
                    yield raw_text
        except (WebSocketDisconnect, RuntimeError):
            return

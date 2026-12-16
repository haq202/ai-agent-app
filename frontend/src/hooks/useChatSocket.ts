import { useCallback, useEffect, useRef, useState } from "react";
import { getValidAccessToken } from "../lib/api";
import type { ChatEvent } from "../lib/types";

export type SocketStatus = "connecting" | "ready" | "closed";

/** Quản lý kết nối WebSocket chat: xác thực, tự kết nối lại, chuyển tiếp sự kiện. */
export function useChatSocket(onEvent: (event: ChatEvent) => void) {
  const [status, setStatus] = useState<SocketStatus>("connecting");
  const wsRef = useRef<WebSocket | null>(null);
  const readyRef = useRef(false);
  const onEventRef = useRef(onEvent);

  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    let disposed = false;
    let retry = 0;
    let timer: number | undefined;

    const connect = async () => {
      setStatus("connecting");
      const token = await getValidAccessToken();
      if (disposed) return;
      if (!token) {
        setStatus("closed");
        return;
      }

      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(
        `${proto}://${window.location.host}/api/chat/ws`,
      );
      wsRef.current = ws;

      ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token }));
      ws.onmessage = (msg) => {
        const event = JSON.parse(msg.data as string) as ChatEvent;
        if (event.type === "ready") {
          readyRef.current = true;
          retry = 0;
          setStatus("ready");
          return;
        }
        onEventRef.current(event);
      };
      ws.onerror = () => ws.close();
      ws.onclose = () => {
        readyRef.current = false;
        if (disposed) return;
        setStatus("closed");
        const delay = Math.min(1000 * 2 ** retry, 15000);
        retry += 1;
        timer = window.setTimeout(() => void connect(), delay);
      };
    };

    void connect();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      wsRef.current?.close();
    };
  }, []);

  const send = useCallback(
    (
      query: string,
      conversationId: string | null,
      editMessageId: number | null = null,
    ): boolean => {
      const ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN || !readyRef.current)
        return false;
      ws.send(
        JSON.stringify({
          type: "chat",
          query,
          conversation_id: conversationId,
          edit_message_id: editMessageId,
        }),
      );
      return true;
    },
    [],
  );

  return { status, send };
}

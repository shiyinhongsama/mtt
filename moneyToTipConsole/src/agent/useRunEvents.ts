import { useEffect, useRef } from "react";
import { streamRunEvents } from "./api";
import type { RunEvent } from "./api";

/**
 * 订阅一个 run 的 SSE；断线 1.5s 后用 Last-Event-ID（after）重连，nonce 变化可强制重订。
 * 所有状态以服务端为准：这里只传事件，不推测 run 状态。
 */
export function useRunEvents(runId: number | null, nonce: number, callbacks: {
  onEvent: (event: RunEvent) => void;
  onClose: (status: string) => void;
}) {
  const callbacksRef = useRef(callbacks);
  callbacksRef.current = callbacks;

  useEffect(() => {
    if (runId == null) return;
    let lastEventId = 0;
    let stopped = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();

    const connect = () => {
      void streamRunEvents(runId, {
        onEvent: (event) => {
          lastEventId = Math.max(lastEventId, event.id);
          callbacksRef.current.onEvent(event);
        },
        onClose: (status) => {
          stopped = true;
          callbacksRef.current.onClose(status);
        },
        onError: () => {
          if (!stopped && !controller.signal.aborted) {
            retry = setTimeout(connect, 1500);
          }
        },
      }, { after: lastEventId, signal: controller.signal });
    };
    connect();

    return () => {
      stopped = true;
      controller.abort();
      if (retry) clearTimeout(retry);
    };
  }, [runId, nonce]);
}

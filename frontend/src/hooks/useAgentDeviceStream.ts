import { useEffect, useRef } from 'react';
import type { AgentDevice } from '../types';

const API_BASE = import.meta.env.VITE_API_URL ?? '';

/**
 * Subscribe to device detail SSE updates (location / presence).
 * Uses fetch + Authorization because EventSource cannot send Bearer tokens.
 */
export function useAgentDeviceStream(
  deviceId: string | undefined,
  onDevice: (device: AgentDevice) => void,
  enabled = true,
) {
  const onDeviceRef = useRef(onDevice);
  onDeviceRef.current = onDevice;

  useEffect(() => {
    if (!deviceId || !enabled) return;

    const token = localStorage.getItem('token');
    if (!token) return;

    const controller = new AbortController();
    let cancelled = false;

    async function run() {
      try {
        const res = await fetch(`${API_BASE}/api/agent/devices/${deviceId}/stream`, {
          headers: {
            Authorization: `Bearer ${token}`,
            Accept: 'text/event-stream',
          },
          signal: controller.signal,
        });
        if (!res.ok || !res.body) return;

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (!cancelled) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const chunks = buffer.split('\n\n');
          buffer = chunks.pop() || '';
          for (const chunk of chunks) {
            const dataLine = chunk
              .split('\n')
              .find((line) => line.startsWith('data:'));
            if (!dataLine) continue;
            try {
              const payload = JSON.parse(dataLine.slice(5).trim()) as AgentDevice;
              onDeviceRef.current(payload);
            } catch {
              /* ignore malformed frames */
            }
          }
        }
      } catch {
        if (cancelled || controller.signal.aborted) return;
        // Brief backoff then reconnect.
        await new Promise((r) => window.setTimeout(r, 4000));
        if (!cancelled) void run();
      }
    }

    void run();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [deviceId, enabled]);
}

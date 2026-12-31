import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import type { ClientMessage, ServerMessage } from "../api/types.gen";
import {
  applyServerMessage,
  emptyRoom,
  lastSeq,
  type RoomState,
} from "./events";

const MAX_BACKOFF_MS = 30_000;

function socketUrl(): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/ws`;
}

/**
 * The live connection: reconnects with backoff and, after every reconnect,
 * asks for each known meeting's events after the last one it has
 * (catch-up by sequence number).
 */
export function useMeetingSocket(): {
  room: RoomState;
  connected: boolean;
  send: (message: ClientMessage) => boolean;
  ingest: (message: ServerMessage) => void;
} {
  const [room, dispatch] = useReducer(applyServerMessage, emptyRoom);
  const [connected, setConnected] = useState(false);
  const socket = useRef<WebSocket | null>(null);
  const roomRef = useRef(room);
  roomRef.current = room;

  useEffect(() => {
    let backoffMs = 1000;
    let stopped = false;
    let retry: ReturnType<typeof setTimeout> | undefined;

    const connect = () => {
      const ws = new WebSocket(socketUrl());
      socket.current = ws;
      ws.onopen = () => {
        backoffMs = 1000;
        setConnected(true);
        for (const [meetingId, events] of Object.entries(
          roomRef.current.events,
        )) {
          const catchUp: ClientMessage = {
            type: "catch_up",
            meeting_id: meetingId,
            after_seq: lastSeq(events),
          };
          ws.send(JSON.stringify(catchUp));
        }
      };
      ws.onmessage = (message) => {
        dispatch(JSON.parse(String(message.data)) as ServerMessage);
      };
      ws.onclose = () => {
        setConnected(false);
        if (!stopped) {
          retry = setTimeout(connect, backoffMs);
          backoffMs = Math.min(backoffMs * 2, MAX_BACKOFF_MS);
        }
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      socket.current?.close();
    };
  }, []);

  const send = useCallback((message: ClientMessage) => {
    const ws = socket.current;
    if (ws === null || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify(message));
    return true;
  }, []);

  return { room, connected, send, ingest: dispatch };
}

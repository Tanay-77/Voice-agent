"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  DisconnectReason,
  Participant,
  Room,
  RoomEvent,
  Track,
} from "livekit-client";

type UiStatus = "Ready" | "Connecting" | "Listening" | "Thinking" | "Speaking";

interface TranscriptLine {
  id: string;
  speaker: "You" | "Agent";
  text: string;
}

const AGENT_STATE_TO_STATUS: Record<string, UiStatus> = {
  initializing: "Connecting",
  idle: "Connecting",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
};

function mapAgentState(participant: Participant): UiStatus | null {
  const raw = participant.attributes?.["lk.agent.state"];
  if (!raw) return null;
  return AGENT_STATE_TO_STATUS[raw] ?? null;
}

function toPlainError(err: unknown): string {
  const name = err instanceof Error ? err.name : "";
  const msg = err instanceof Error ? err.message : String(err);

  if (
    name === "NotAllowedError" ||
    name === "PermissionDeniedError" ||
    /permission|not allowed|denied/i.test(msg)
  ) {
    return "Microphone permission was denied. Please allow mic access in Chrome and try again.";
  }
  if (name === "NotFoundError" || /not found|no .*device/i.test(msg)) {
    return "No microphone was found on this device.";
  }
  if (
    (typeof window !== "undefined" && !window.isSecureContext) ||
    /secure context|mediaDevices|getUserMedia/i.test(msg)
  ) {
    return "Microphone needs HTTPS (or localhost). Open this app over HTTPS and try again.";
  }
  if (/401|unauthorized|invalid token/i.test(msg)) {
    return "LiveKit keys were rejected. Check LIVEKIT_URL, LIVEKIT_API_KEY, and LIVEKIT_API_SECRET in web/.env.local and restart the server.";
  }
  if (/not configured|environment variables/i.test(msg)) {
    return "LiveKit keys are missing in web/.env.local. Add them and restart the server.";
  }
  return "Could not connect to the voice assistant. Check your internet and try again.";
}

export default function HomePage() {
  const [status, setStatus] = useState<UiStatus>("Ready");
  const [error, setError] = useState<string | null>(null);
  const [transcripts, setTranscripts] = useState<TranscriptLine[]>([]);

  const roomRef = useRef<Room | null>(null);
  const audioBoxRef = useRef<HTMLDivElement | null>(null);
  const wakeLockRef = useRef<WakeLockSentinel | null>(null);
  const userStoppedRef = useRef(false);
  const callActiveRef = useRef(false);

  const releaseWakeLock = useCallback(async () => {
    const lock = wakeLockRef.current;
    wakeLockRef.current = null;
    if (lock && !lock.released) {
      try {
        await lock.release();
      } catch {
        // Ignore release errors when browser already dropped the lock.
      }
    }
  }, []);

  const requestWakeLock = useCallback(async () => {
    if (typeof navigator === "undefined" || !("wakeLock" in navigator)) return;
    try {
      if (!wakeLockRef.current || wakeLockRef.current.released) {
        wakeLockRef.current = await navigator.wakeLock.request("screen");
      }
    } catch {
      // Screen Wake Lock can be rejected on low battery or unsupported browsers.
    }
  }, []);

  const cleanupRoom = useCallback(async () => {
    callActiveRef.current = false;
    const room = roomRef.current;
    roomRef.current = null;
    if (room) {
      room.removeAllListeners();
      try {
        room.unregisterTextStreamHandler("lk.transcription");
      } catch {
        // Handler may not be registered if setup failed early.
      }
      await room.disconnect();
    }
    if (audioBoxRef.current) {
      audioBoxRef.current.replaceChildren();
    }
    await releaseWakeLock();
  }, [releaseWakeLock]);

  const stopCall = useCallback(async () => {
    userStoppedRef.current = true;
    await cleanupRoom();
    setStatus("Ready");
  }, [cleanupRoom]);

  const startCall = useCallback(async () => {
    if (callActiveRef.current) return;
    userStoppedRef.current = false;
    callActiveRef.current = true;
    setError(null);
    setTranscripts([]);
    setStatus("Connecting");

    await requestWakeLock();

    const room = new Room({
      adaptiveStream: true,
      dynacast: true,
    });
    roomRef.current = room;

    const syncRemoteAgentState = (participant: Participant) => {
      if (!participant.isAgent) return;
      const mapped = mapAgentState(participant);
      if (mapped) setStatus(mapped);
    };

    room.on(RoomEvent.ParticipantConnected, syncRemoteAgentState);
    room.on(RoomEvent.ParticipantAttributesChanged, (_changed, participant) => {
      syncRemoteAgentState(participant);
    });

    room.on(RoomEvent.TrackSubscribed, (track) => {
      if (track.kind !== Track.Kind.Audio || !audioBoxRef.current) return;
      const el = track.attach();
      el.autoplay = true;
      el.setAttribute("playsinline", "true");
      audioBoxRef.current.appendChild(el);
      void el.play().catch(() => {});
    });

    room.on(RoomEvent.TrackUnsubscribed, (track) => {
      for (const el of track.detach()) {
        el.remove();
      }
    });

    room.on(RoomEvent.Disconnected, (reason) => {
      const wasUserStop =
        userStoppedRef.current || reason === DisconnectReason.CLIENT_INITIATED;
      void cleanupRoom();
      setStatus("Ready");
      if (!wasUserStop) {
        setError("Connection dropped. Check your internet and try again.");
      }
    });

    room.registerTextStreamHandler(
      "lk.transcription",
      async (reader, participantInfo) => {
        let message = "";
        try {
          message = (await reader.readAll()).trim();
        } catch {
          return;
        }
        if (!message) return;

        const attrs = reader.info.attributes;
        if (!attrs?.["lk.transcribed_track_id"]) return;

        const segmentId = attrs["lk.segment_id"] ?? reader.info.id;
        const speaker: "You" | "Agent" =
          participantInfo.identity === room.localParticipant.identity
            ? "You"
            : "Agent";

        setTranscripts((prev) => {
          const idx = prev.findIndex((item) => item.id === segmentId);
          const entry: TranscriptLine = { id: segmentId, speaker, text: message };
          const next =
            idx >= 0
              ? prev.map((item, i) => (i === idx ? entry : item))
              : [...prev, entry];
          return next.slice(-2);
        });
      }
    );

    try {
      const res = await fetch("/api/token", { method: "POST" });
      const data = (await res.json()) as {
        token?: string;
        url?: string;
        error?: string;
      };
      if (!res.ok) {
        throw new Error(data.error || "Token request failed");
      }
      if (!data.token || !data.url) {
        throw new Error("Invalid token response");
      }

      await room.connect(data.url, data.token);
      await room.startAudio();
      await room.localParticipant.setMicrophoneEnabled(true);

      for (const participant of room.remoteParticipants.values()) {
        syncRemoteAgentState(participant);
      }
    } catch (err) {
      console.error("Voice call error:", err);
      await cleanupRoom();
      setStatus("Ready");
      setError(toPlainError(err));
    }
  }, [cleanupRoom, requestWakeLock]);

  useEffect(() => {
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible" && callActiveRef.current) {
        void requestWakeLock();
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      document.removeEventListener("visibilitychange", onVisibilityChange);
      userStoppedRef.current = true;
      void cleanupRoom();
    };
  }, [cleanupRoom, requestWakeLock]);

  const isRunning = status !== "Ready";

  return (
    <main className="flex h-dvh w-full flex-col items-center justify-between overflow-hidden bg-zinc-950 px-6 py-8 text-white select-none">
      <div className="flex w-full max-w-md flex-col items-center text-center">
        <p className="text-2xl font-semibold tracking-wide text-zinc-100">
          {status}
        </p>
        {!isRunning && !error && (
          <p className="mt-2 text-base text-zinc-300">
            Tap Start and allow microphone access to talk.
          </p>
        )}
      </div>

      <div className="flex flex-col items-center justify-center">
        <button
          type="button"
          onClick={isRunning ? () => void stopCall() : () => void startCall()}
          disabled={status === "Connecting"}
          aria-label={isRunning ? "Stop voice assistant" : "Start voice assistant"}
          className={`flex h-60 w-60 items-center justify-center rounded-full text-4xl font-bold tracking-wide text-white shadow-2xl transition-transform active:scale-95 touch-manipulation ${
            status === "Connecting"
              ? "bg-amber-600 opacity-90"
              : isRunning
                ? "bg-red-600 hover:bg-red-500"
                : "bg-emerald-600 hover:bg-emerald-500"
          }`}
        >
          {isRunning ? "Stop" : "Start"}
        </button>
      </div>

      <div className="flex min-h-28 w-full max-w-md flex-col items-center justify-end gap-3 text-center">
        {error ? (
          <div className="flex w-full flex-col items-center gap-3 rounded-2xl border border-red-500/40 bg-red-950/60 p-4">
            <p className="text-base font-medium text-red-100">{error}</p>
            <button
              type="button"
              onClick={() => void startCall()}
              className="w-full rounded-xl bg-white px-6 py-3 text-lg font-bold text-zinc-950 active:scale-95 touch-manipulation"
            >
              Try again
            </button>
          </div>
        ) : (
          <div className="flex w-full flex-col gap-1.5">
            {transcripts.map((line) => (
              <p
                key={line.id}
                className="line-clamp-2 text-base leading-snug text-zinc-200"
              >
                <span className="font-semibold text-emerald-400">
                  {line.speaker}:{" "}
                </span>
                {line.text}
              </p>
            ))}
          </div>
        )}
      </div>

      <div ref={audioBoxRef} className="hidden" aria-hidden="true" />
    </main>
  );
}

// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useCallback, useLayoutEffect, useRef, useState } from "react";

import { apiFetch, apiUrl } from "@/lib/api";
import { stripAudioMimeParameters } from "@/lib/voice-mime";

export type RecorderState = "idle" | "requesting" | "recording" | "transcribing";

/**
 * Microphone capture → backend transcription. Records via MediaRecorder, posts
 * the clip to ``/api/voice/stt`` (which uses the admin-configured STT
 * provider), and hands the transcript back through ``onTranscript``.
 */
export function useVoiceRecorder(onTranscript: (text: string) => void, active = true) {
  const [state, setState] = useState<RecorderState>("idle");
  const [error, setError] = useState<string | null>(null);
  const permissionRequestRef = useRef<symbol | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const transcriptionRef = useRef<AbortController | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const onTranscriptRef = useRef(onTranscript);
  onTranscriptRef.current = onTranscript;

  const releaseStream = useCallback(() => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }, []);

  const start = useCallback(async () => {
    if (!active || state !== "idle" || permissionRequestRef.current) return;
    setError(null);
    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setError("Recording is not supported in this browser.");
      return;
    }
    const request = Symbol();
    permissionRequestRef.current = request;
    setState("requesting");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (reason) {
      if (permissionRequestRef.current !== request) return;
      permissionRequestRef.current = null;
      setError(reason instanceof DOMException && reason.name === "NotAllowedError"
        ? "Allow microphone access in your browser, or type your question." : "No microphone is available. You can type your question.");
      setState("idle");
      return;
    }
    if (permissionRequestRef.current !== request) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    permissionRequestRef.current = null;
    streamRef.current = stream;
    let recorder: MediaRecorder;
    try {
      recorder = new MediaRecorder(stream);
      recorder.start();
    } catch {
      releaseStream();
      setError("Recording could not start.");
      setState("idle");
      return;
    }
    chunksRef.current = [];
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) chunksRef.current.push(event.data);
    };
    recorder.onstop = async () => {
      if (recorderRef.current !== recorder) return;
      recorderRef.current = null;
      const mimeType = stripAudioMimeParameters(recorder.mimeType);
      releaseStream();
      const blob = new Blob(chunksRef.current, { type: mimeType });
      chunksRef.current = [];
      if (!blob.size) {
        setState("idle");
        return;
      }
      setState("transcribing");
      const controller = new AbortController();
      transcriptionRef.current = controller;
      try {
        const ext = mimeType.includes("ogg")
          ? "ogg"
          : mimeType.includes("mp4")
            ? "mp4"
            : "webm";
        const form = new FormData();
        form.append("file", blob, `recording.${ext}`);
        const resp = await apiFetch(apiUrl("/api/voice/stt"), {
          method: "POST",
          body: form,
          signal: controller.signal,
        });
        if (!resp.ok) {
          throw new Error("Transcription failed. Try again or type your question.");
        }
        const data = (await resp.json()) as { text?: string };
        const text = (data.text || "").trim();
        if (text && !controller.signal.aborted) onTranscriptRef.current(text);
      } catch {
        if (!controller.signal.aborted) setError("Transcription failed. Try again or type your question.");
      } finally {
        if (transcriptionRef.current === controller) {
          transcriptionRef.current = null;
          setState("idle");
        }
      }
    };
    recorderRef.current = recorder;
    setState("recording");
  }, [active, releaseStream, state]);

  const stop = useCallback(() => {
    if (permissionRequestRef.current) {
      permissionRequestRef.current = null;
      setState("idle");
      return;
    }
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      setState("transcribing");
      recorder.stop(); // fires onstop → transcribe
    }
  }, []);

  const toggle = useCallback(() => {
    if (permissionRequestRef.current || state === "recording") stop();
    else if (state === "idle") void start();
  }, [start, state, stop]);

  const discard = useCallback(() => {
    permissionRequestRef.current = null;
    transcriptionRef.current?.abort();
    transcriptionRef.current = null;
    const recorder = recorderRef.current;
    recorderRef.current = null;
    if (recorder) {
      recorder.onstop = null;
      recorder.ondataavailable = null;
      if (recorder.state !== "inactive") recorder.stop();
    }
    chunksRef.current = [];
    releaseStream();
  }, [releaseStream]);

  // Discard unsent audio when the composing surface is hidden or unmounted.
  useLayoutEffect(() => {
    if (!active) setState("idle");
    return discard;
  }, [active, discard]);

  return { state, error, toggle, start, stop, clearError: () => setError(null) };
}

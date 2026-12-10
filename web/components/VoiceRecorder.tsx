"use client";

import { useEffect, useRef, useState } from "react";
import { call } from "@/lib/api";
import { voiceSeconds, wav } from "@/lib/voice";

type Capture = {
  context: AudioContext;
  stream: MediaStream;
  processor: ScriptProcessorNode;
  chunks: Float32Array[];
  timer: ReturnType<typeof setTimeout>;
  samples: number;
};

function close(capture: Capture) {
  clearTimeout(capture.timer);
  capture.processor.onaudioprocess = null;
  capture.processor.disconnect();
  capture.stream.getTracks().forEach((track) => track.stop());
  void capture.context.close().catch(() => {});
}

export default function VoiceRecorder({ disabled, onTranscript }: {
  disabled: boolean; onTranscript: (text: string) => void;
}) {
  const [state, setState] = useState<"idle" | "permission" | "recording" | "uploading">("idle");
  const [error, setError] = useState("");
  const capture = useRef<Capture>(null);
  const upload = useRef<AbortController>(null);
  const generation = useRef(0);
  const transcript = useRef(onTranscript);
  transcript.current = onTranscript;

  useEffect(() => () => {
    generation.current += 1;
    if (capture.current) close(capture.current);
    capture.current = null;
    upload.current?.abort();
  }, []);

  async function stop(send: boolean) {
    const current = capture.current;
    capture.current = null;
    if (current) close(current);
    if (!send || !current?.samples) {
      generation.current += 1;
      upload.current?.abort();
      setState("idle");
      return;
    }
    const active = new AbortController();
    upload.current = active;
    setState("uploading");
    try {
      const { text } = await call<{ text: string }>("/voice/transcribe", {
        method: "POST", body: new Blob([wav(current.chunks, current.context.sampleRate)], { type: "audio/wav" }),
        signal: active.signal,
      });
      if (!active.signal.aborted) transcript.current(text);
    } catch (failure) {
      if (!active.signal.aborted) setError(failure instanceof Error ? failure.message : "Transcription failed.");
    } finally {
      if (upload.current === active) {
        upload.current = null;
        if (!active.signal.aborted) setState("idle");
      }
    }
  }

  async function start() {
    const current = ++generation.current;
    setState("permission");
    setError("");
    let context: AudioContext | undefined;
    let stream: MediaStream | undefined;
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("Microphone access is unavailable in this browser.");
      context = new AudioContext({ sampleRate: 16000 });
      const ready = context.resume();
      void ready.catch(() => {});
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
      if (generation.current !== current) {
        stream.getTracks().forEach((track) => track.stop());
        await context.close();
        return;
      }
      await ready;
      if (generation.current !== current) {
        stream.getTracks().forEach((track) => track.stop());
        await context.close();
        return;
      }
      const processor = context.createScriptProcessor(4096, 1, 1);
      const node = context.createMediaStreamSource(stream);
      const entry: Capture = {
        context, stream, processor, chunks: [], samples: 0,
        timer: setTimeout(() => void stop(true), voiceSeconds * 1000),
      };
      capture.current = entry;
      processor.onaudioprocess = ({ inputBuffer }) => {
        if (capture.current !== entry) return;
        const available = voiceSeconds * entry.context.sampleRate - entry.samples;
        const chunk = inputBuffer.getChannelData(0).slice(0, available);
        entry.chunks.push(chunk);
        entry.samples += chunk.length;
        if (entry.samples >= voiceSeconds * entry.context.sampleRate) void stop(true);
      };
      node.connect(processor);
      processor.connect(context.destination);
      setState("recording");
    } catch {
      stream?.getTracks().forEach((track) => track.stop());
      if (context && context.state !== "closed") void context.close().catch(() => {});
      if (generation.current === current) {
        setError("Microphone access failed. Check your browser permissions.");
        setState("idle");
      }
    }
  }

  return <div className="row" aria-label="Voice dictation">
    {state === "idle" ? <button className="btn" type="button" disabled={disabled} onClick={() => void start()}>
      Start dictation
    </button> : <>
      <span role="status">{state === "permission" ? "Waiting for microphone permission"
        : state === "recording" ? "Recording up to 30 seconds" : "Transcribing…"}</span>
      {state === "recording" && <button className="btn" type="button" onClick={() => void stop(true)}>Transcribe</button>}
      <button className="btn" type="button" onClick={() => void stop(false)}>Cancel dictation</button>
    </>}
    <span className="small muted">Audio goes to the configured speech provider.</span>
    {error && <p role="alert">{error}</p>}
  </div>;
}

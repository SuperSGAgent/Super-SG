"use client";

import { useEffect, useRef, useState } from "react";
import { LoaderCircle, Mic, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { transcribeSpeech } from "@/lib/owner-api";

const MAX_RECORDING_SECONDS = 120;

export function VoiceInputButton({
  disabled = false,
  onTranscript,
  onError,
}: {
  disabled?: boolean;
  onTranscript: (text: string) => void | Promise<void>;
  onError: (message: string) => void;
}) {
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  function release() {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    recorderRef.current = null;
    setRecording(false);
    setSeconds(0);
  }

  function stop() {
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
  }

  async function transcribe(blob: Blob) {
    setTranscribing(true);
    try {
      const result = await transcribeSpeech(blob);
      if (!result.text.trim()) throw new Error("没有检测到有效语音，请重新录音。");
      await onTranscript(result.text);
    } catch (cause) {
      onError(cause instanceof Error ? cause.message : "语音识别失败，请重试。");
    } finally {
      setTranscribing(false);
    }
  }

  async function start() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      onError("当前浏览器不支持录音，请使用最新版 Chrome、Safari 或 Edge。");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].find((type) => MediaRecorder.isTypeSupported(type));
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      streamRef.current = stream;
      recorderRef.current = recorder;
      chunksRef.current = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data); };
      recorder.onerror = () => { release(); onError("录音中断，请重新尝试。"); };
      recorder.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        chunksRef.current = [];
        release();
        if (!blob.size) { onError("没有检测到有效语音，请重新录音。"); return; }
        void transcribe(blob);
      };
      recorder.start(250);
      setRecording(true);
      setSeconds(0);
      timerRef.current = setInterval(() => {
        setSeconds((current) => {
          if (current + 1 >= MAX_RECORDING_SECONDS) stop();
          return current + 1;
        });
      }, 1000);
    } catch {
      release();
      onError("无法使用麦克风，请允许浏览器访问麦克风后重试。");
    }
  }

  useEffect(() => () => {
    if (timerRef.current) clearInterval(timerRef.current);
    streamRef.current?.getTracks().forEach((track) => track.stop());
  }, []);

  return <Button
    type="button"
    variant={recording ? "destructive" : "outline"}
    aria-label={recording ? "停止录音" : transcribing ? "正在识别语音" : "开始录音"}
    title={recording ? "停止录音" : transcribing ? "正在识别语音" : "开始录音"}
    onClick={() => recording ? stop() : void start()}
    disabled={(disabled && !recording) || transcribing}
  >
    {transcribing ? <LoaderCircle className="animate-spin" /> : recording ? <><Square className="fill-current" /><span className="tabular-nums">{seconds}s</span></> : <Mic />}
  </Button>;
}

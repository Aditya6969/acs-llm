"use client";

import { useAuth } from "@clerk/nextjs";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import ProgressDetail from "../../progress/ProgressDetail";

type Evaluation = {
  overall_quality: string;
  missed_concepts: string[];
  checkride_result?: "pass" | "fail" | null;
  elements_addressed?: { element_code: string; demonstrated: boolean }[];
};

type Source = {
  source_id: string;
  doc_title: string;
  section_path: string;
  page_start: number;
  page_end: number;
  url: string | null;
  locator: string;
};

type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  evaluation?: Evaluation | null;
  sources?: Source[] | null;
  created_at: string;
};

type TaskProgress = {
  progress_pct: number;
  elements_touched: number;
  elements_total: number;
};

type SessionMode = "tutor" | "checkride" | "mock_oral";

type DebriefEntry = { element_code: string; result: string; quality: string };

function buildDebrief(messages: Message[]): DebriefEntry[] {
  const byElement = new Map<string, DebriefEntry>();
  for (const m of messages) {
    const evaluation = m.evaluation;
    if (!evaluation?.checkride_result) continue;
    for (const entry of evaluation.elements_addressed ?? []) {
      byElement.set(entry.element_code, {
        element_code: entry.element_code,
        result: evaluation.checkride_result,
        quality: evaluation.overall_quality,
      });
    }
  }
  return Array.from(byElement.values());
}

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export default function ChatPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const { getToken } = useAuth();
  const router = useRouter();

  const [taskCode, setTaskCode] = useState<string | null>(null);
  const [taskTitle, setTaskTitle] = useState<string>("");
  const [mode, setMode] = useState<SessionMode>("tutor");
  const [progress, setProgress] = useState<TaskProgress | null>(null);
  const [showProgressDetail, setShowProgressDetail] = useState(false);
  const [sessionComplete, setSessionComplete] = useState(false);
  const [ending, setEnding] = useState(false);

  const [messages, setMessages] = useState<Message[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [input, setInput] = useState("");
  const [openSourcesFor, setOpenSourcesFor] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  // Voice: push-to-talk transcription in, spoken examiner replies out.
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [voiceOn, setVoiceOn] = useState(false);
  const voiceOnRef = useRef(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  async function playMessageAudio(messageId: string) {
    try {
      const token = await getToken();
      const res = await fetch(`${API_URL}/voice/messages/${messageId}/audio`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return;
      const url = URL.createObjectURL(await res.blob());
      audioRef.current?.pause();
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch {
      // autoplay blocked or fetch failed -- text is still on screen
    }
  }

  async function startRecording() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        if (blob.size === 0) return;
        setTranscribing(true);
        try {
          const token = await getToken();
          const form = new FormData();
          form.append("audio", blob, "answer.webm");
          const res = await fetch(`${API_URL}/voice/sessions/${sessionId}/transcribe`, {
            method: "POST",
            headers: { Authorization: `Bearer ${token}` },
            body: form,
          });
          if (res.ok) {
            const { text } = await res.json();
            // land in the input box for review before sending (mis-transcription safety)
            setInput((prev) => (prev ? `${prev} ${text}` : text));
          } else {
            alert(`Transcription failed: ${res.status}`);
          }
        } finally {
          setTranscribing(false);
        }
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch {
      alert("Microphone access was denied or is unavailable.");
    }
  }

  function stopRecording() {
    recorderRef.current?.stop();
    recorderRef.current = null;
    setRecording(false);
  }

  const debrief = useMemo(() => buildDebrief(messages), [messages]);

  async function respond(content: string | null) {
    setIsStreaming(true);
    setStreamingText("");

    if (content) {
      setMessages((prev) => [
        ...prev,
        { id: `pending-${Date.now()}`, role: "user", content, created_at: new Date().toISOString() },
      ]);
    }

    const token = await getToken();
    const res = await fetch(`${API_URL}/chat/sessions/${sessionId}/respond`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    });

    if (!res.ok || !res.body) {
      setIsStreaming(false);
      alert(`Failed to get a response: ${res.status}`);
      return;
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let fullText = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let boundary: number;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        const raw = buffer.slice(0, boundary).trim();
        buffer = buffer.slice(boundary + 2);
        if (!raw.startsWith("data: ")) continue;

        const evt = JSON.parse(raw.slice("data: ".length));
        if (evt.type === "delta") {
          fullText += evt.text;
          setStreamingText(fullText);
        } else if (evt.type === "done") {
          setMessages((prev) => [
            ...prev,
            {
              id: evt.message_id,
              role: "assistant",
              content: fullText,
              evaluation: evt.evaluation,
              sources: evt.sources,
              created_at: new Date().toISOString(),
            },
          ]);
          setStreamingText("");
          if (evt.task_progress) setProgress(evt.task_progress);
          if (evt.session_complete) setSessionComplete(true);
          if (voiceOnRef.current) playMessageAudio(evt.message_id);
        }
      }
    }

    setIsStreaming(false);
  }

  async function endSession() {
    setEnding(true);
    const token = await getToken();
    await fetch(`${API_URL}/chat/sessions/${sessionId}/end`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
    });
    router.push("/dashboard");
  }

  useEffect(() => {
    let cancelled = false;

    (async () => {
      const token = await getToken();
      const res = await fetch(`${API_URL}/chat/sessions/${sessionId}`, {
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
      });
      const data = await res.json();
      if (cancelled) return;

      setMessages(data.messages);
      setTaskCode(data.task_code);
      setMode(data.mode);
      setSessionComplete(data.ended_at !== null);
      setLoaded(true);

      const progressRes = await fetch(`${API_URL}/progress/tasks/${data.task_code}`, {
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
      });
      if (progressRes.ok && !cancelled) {
        const progressData = await progressRes.json();
        setTaskTitle(progressData.task_title);
        setProgress({
          progress_pct: progressData.progress_pct,
          elements_touched: progressData.elements_touched,
          elements_total: progressData.elements_total,
        });
      }

      if (data.messages.length === 0 && data.ended_at === null) {
        respond(null);
      }
    })();

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingText]);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim() || isStreaming || sessionComplete) return;
    const content = input.trim();
    setInput("");
    respond(content);
  }

  return (
    <div className="flex flex-1 flex-col items-center bg-zinc-50 font-sans dark:bg-black">
      <div className="flex w-full max-w-2xl flex-1 flex-col gap-4 px-4 py-8">
        <div className="flex items-center gap-3 border-b border-black/[.08] pb-3 dark:border-white/[.145]">
          <button
            type="button"
            onClick={() => setShowProgressDetail(true)}
            className="flex flex-1 flex-col gap-1 text-left"
            disabled={!taskCode}
          >
            <span className="flex items-center gap-2 text-sm font-medium text-black dark:text-zinc-50">
              {mode === "mock_oral"
                ? "Full Mock Oral"
                : taskCode
                  ? `${taskCode} -- ${taskTitle}`
                  : "Loading..."}
              {mode === "checkride" && (
                <span className="rounded-full bg-red-500/10 px-2 py-0.5 text-xs font-normal text-red-600 dark:text-red-400">
                  Checkride Mode
                </span>
              )}
              {mode === "mock_oral" && (
                <span className="rounded-full bg-red-500/10 px-2 py-0.5 text-xs font-normal text-red-600 dark:text-red-400">
                  Simulated Oral Exam
                </span>
              )}
            </span>
            {progress && (
              <>
                <div className="h-2 w-full rounded bg-black/[.06] dark:bg-white/[.1]">
                  <div
                    className="h-2 rounded bg-emerald-500 transition-all"
                    style={{ width: `${progress.progress_pct}%` }}
                  />
                </div>
                <span className="text-xs text-zinc-500">
                  {progress.progress_pct}% -- {progress.elements_touched}/{progress.elements_total} elements
                </span>
              </>
            )}
          </button>
          <button
            onClick={() => {
              const next = !voiceOn;
              setVoiceOn(next);
              voiceOnRef.current = next;
              if (!next) audioRef.current?.pause();
            }}
            title={voiceOn ? "Voice replies on" : "Voice replies off"}
            className={`h-9 shrink-0 rounded-full border px-3 text-sm ${
              voiceOn
                ? "border-emerald-500 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                : "border-black/[.08] text-black dark:border-white/[.145] dark:text-zinc-50"
            }`}
          >
            {voiceOn ? "🔊" : "🔇"}
          </button>
          <button
            onClick={() => router.push("/dashboard")}
            className="h-9 shrink-0 rounded-full border border-black/[.08] px-4 text-sm text-black dark:border-white/[.145] dark:text-zinc-50"
          >
            Leave
          </button>
          <button
            onClick={endSession}
            disabled={ending || sessionComplete}
            className="h-9 shrink-0 rounded-full border border-black/[.08] px-4 text-sm text-black disabled:opacity-50 dark:border-white/[.145] dark:text-zinc-50"
          >
            {sessionComplete ? "Ended" : ending ? "Ending..." : "End session"}
          </button>
        </div>

        {sessionComplete && (
          <div className="rounded-xl bg-emerald-500/10 px-4 py-3 text-sm text-emerald-700 dark:text-emerald-400">
            {mode === "mock_oral"
              ? "Full mock oral complete -- see the debrief below. This is practice, not an official evaluation."
              : mode === "checkride"
                ? "Simulated checkride complete -- every element has been addressed. This is practice, not an official evaluation."
                : progress && progress.progress_pct >= 100
                  ? "Task complete! Every element has been demonstrated. Session ended."
                  : "This session has ended."}
          </div>
        )}

        {sessionComplete && (mode === "checkride" || mode === "mock_oral") && debrief.length > 0 && (
          <div className="rounded-xl border border-black/[.08] p-4 dark:border-white/[.145]">
            <h3 className="mb-2 text-sm font-medium text-black dark:text-zinc-50">
              Debrief -- areas to review before a real checkride
            </h3>
            <ul className="flex flex-col gap-1">
              {debrief.map((entry) => (
                <li key={entry.element_code} className="flex items-center justify-between gap-2 text-sm">
                  <span className="text-black dark:text-zinc-50">{entry.element_code}</span>
                  <span className="flex items-center gap-2">
                    <span className="text-xs text-zinc-500">{entry.quality}</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs text-white ${
                        entry.result === "pass" ? "bg-emerald-500" : "bg-red-500"
                      }`}
                    >
                      {entry.result.toUpperCase()}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="flex flex-1 flex-col gap-4">
          {!loaded && <p className="text-zinc-500">Loading...</p>}

          {messages.map((m) => (
            <div
              key={m.id}
              className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-4 py-2 ${
                m.role === "user"
                  ? "self-end bg-foreground text-background"
                  : "self-start bg-white text-black dark:bg-zinc-900 dark:text-zinc-50"
              }`}
            >
              {m.content}
              {m.evaluation && (
                <div className="mt-2 flex items-center gap-2 text-xs opacity-70">
                  <span>quality: {m.evaluation.overall_quality}</span>
                  {m.evaluation.checkride_result && (
                    <span
                      className={`rounded-full px-2 py-0.5 font-medium text-white ${
                        m.evaluation.checkride_result === "pass" ? "bg-emerald-500" : "bg-red-500"
                      }`}
                    >
                      {m.evaluation.checkride_result.toUpperCase()}
                    </span>
                  )}
                </div>
              )}
              {m.sources && m.sources.length > 0 && (
                <div className="mt-2">
                  <button
                    type="button"
                    onClick={() => setOpenSourcesFor(openSourcesFor === m.id ? null : m.id)}
                    className="text-xs font-medium underline opacity-70"
                  >
                    Sources ({m.sources.length})
                  </button>
                  {openSourcesFor === m.id && (
                    <ul className="mt-2 flex flex-col gap-2 border-t border-black/[.08] pt-2 dark:border-white/[.145]">
                      {m.sources.map((s, i) => (
                        <li key={i} className="text-xs">
                          <div className="font-medium">
                            {s.doc_title}
                            {s.section_path ? ` -- ${s.section_path}` : ""}
                            {s.page_start ? ` (p.${s.page_start}${s.page_end && s.page_end !== s.page_start ? `-${s.page_end}` : ""})` : ""}
                          </div>
                          <div className="opacity-70">Search for: &ldquo;{s.locator}&rdquo;</div>
                          {s.url && (
                            <a
                              href={s.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="underline"
                            >
                              Open source
                            </a>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          ))}

          {isStreaming && streamingText && (
            <div className="max-w-[85%] self-start whitespace-pre-wrap rounded-2xl bg-white px-4 py-2 text-black dark:bg-zinc-900 dark:text-zinc-50">
              {streamingText}
            </div>
          )}
          {isStreaming && !streamingText && (
            <div className="self-start text-sm text-zinc-500">Thinking...</div>
          )}

          <div ref={bottomRef} />
        </div>

        {!sessionComplete && (
          <form onSubmit={handleSubmit} className="flex gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={isStreaming}
              placeholder={
                recording ? "Listening..." : transcribing ? "Transcribing..." : "Type or speak your answer..."
              }
              className="flex-1 rounded-full border border-black/[.08] px-4 py-2 dark:border-white/[.145] dark:bg-zinc-900"
            />
            <button
              type="button"
              onClick={recording ? stopRecording : startRecording}
              disabled={isStreaming || transcribing}
              title={recording ? "Stop recording" : "Record your answer"}
              className={`rounded-full border px-4 py-2 disabled:opacity-50 ${
                recording
                  ? "animate-pulse border-red-500 bg-red-500/10 text-red-600 dark:text-red-400"
                  : "border-black/[.08] text-black dark:border-white/[.145] dark:text-zinc-50"
              }`}
            >
              {recording ? "■" : "🎤"}
            </button>
            <button
              type="submit"
              disabled={isStreaming || !input.trim()}
              className="rounded-full bg-foreground px-5 py-2 text-background disabled:opacity-50"
            >
              Send
            </button>
          </form>
        )}
      </div>

      {showProgressDetail && taskCode && (
        <ProgressDetail taskCode={taskCode} onClose={() => setShowProgressDetail(false)} />
      )}
    </div>
  );
}

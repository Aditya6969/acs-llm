"use client";

import { useAuth } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import { useState } from "react";

type ReviewEntry = {
  element_code: string;
  element_text: string;
  kind: string | null;
  task_code: string;
  task_title: string;
  score: number;
  best_quality: string;
  missed_concepts: string[];
  times_addressed: number;
};

type NextTask = {
  task_code: string;
  task_title: string;
  progress_pct: number;
  rating_id: string;
  rating_title: string;
} | null;

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export default function ReviewQueue({
  entries,
  nextTask,
}: {
  entries: ReviewEntry[];
  nextTask: NextTask;
}) {
  const { getToken } = useAuth();
  const router = useRouter();
  const [starting, setStarting] = useState<string | null>(null);

  async function practice(taskCode: string) {
    setStarting(taskCode);
    try {
      const token = await getToken();
      const res = await fetch(`${API_URL}/chat/sessions`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ task_code: taskCode, mode: "tutor" }),
      });
      if (!res.ok) throw new Error(`${res.status}: ${await res.text()}`);
      router.push(`/chat/${(await res.json()).id}`);
    } catch (err) {
      alert(`Failed to start session: ${err}`);
      setStarting(null);
    }
  }

  if (!nextTask && entries.length === 0) return null;

  return (
    <section className="flex flex-col gap-3">
      {nextTask && (
        <div className="flex items-center justify-between gap-4 rounded-xl border border-emerald-500/40 bg-emerald-500/5 p-4">
          <div className="flex flex-col">
            <span className="text-xs font-medium uppercase tracking-wide text-emerald-600 dark:text-emerald-400">
              Continue studying
            </span>
            <span className="text-sm text-black dark:text-zinc-50">
              {nextTask.task_code} -- {nextTask.task_title} ({nextTask.progress_pct}%)
            </span>
          </div>
          <button
            onClick={() => practice(nextTask.task_code)}
            disabled={starting === nextTask.task_code}
            className="h-9 shrink-0 rounded-full bg-foreground px-4 text-sm text-background disabled:opacity-50"
          >
            {starting === nextTask.task_code ? "Starting..." : "Start"}
          </button>
        </div>
      )}

      {entries.length > 0 && (
        <>
          <h2 className="text-lg font-medium text-black dark:text-zinc-50">Review queue</h2>
          <ul className="flex flex-col gap-2">
            {entries.map((e) => (
              <li
                key={e.element_code}
                className="flex items-center justify-between gap-4 rounded border border-black/[.08] p-3 dark:border-white/[.145]"
              >
                <div className="flex min-w-0 flex-col gap-1">
                  <span className="text-sm text-black dark:text-zinc-50">
                    [{e.element_code}] {e.element_text}
                  </span>
                  <span className="text-xs text-zinc-500">
                    {e.task_title} -- {Math.round(e.score * 100)}%
                    {e.missed_concepts.length > 0 && (
                      <> -- missed: {e.missed_concepts.slice(0, 3).join("; ")}</>
                    )}
                  </span>
                </div>
                <button
                  onClick={() => practice(e.task_code)}
                  disabled={starting === e.task_code}
                  className="h-9 shrink-0 rounded-full border border-black/[.08] px-4 text-sm text-black disabled:opacity-50 dark:border-white/[.145] dark:text-zinc-50"
                >
                  {starting === e.task_code ? "Starting..." : "Practice"}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

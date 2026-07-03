"use client";

import { useAuth } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import { useState } from "react";
import ProgressDetail from "../progress/ProgressDetail";

type Task = { code: string; title: string };
type Area = { code: string; title: string; tasks: Task[] };
type TaskProgress = {
  task_code: string;
  task_title: string;
  progress_pct: number;
  elements_touched: number;
  elements_total: number;
};

export default function TaskPicker({
  areas,
  progressByTask,
}: {
  areas: Area[];
  progressByTask: Record<string, TaskProgress>;
}) {
  const { getToken } = useAuth();
  const router = useRouter();
  const [startingTask, setStartingTask] = useState<string | null>(null);
  const [detailTaskCode, setDetailTaskCode] = useState<string | null>(null);

  async function startSession(taskCode: string, mode: "tutor" | "checkride") {
    const key = `${taskCode}:${mode}`;
    setStartingTask(key);
    try {
      const token = await getToken();
      const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
      const res = await fetch(`${apiUrl}/chat/sessions`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ task_code: taskCode, mode }),
      });
      if (!res.ok) {
        throw new Error(`${res.status}: ${await res.text()}`);
      }
      const session = await res.json();
      router.push(`/chat/${session.id}`);
    } catch (err) {
      alert(`Failed to start session: ${err}`);
      setStartingTask(null);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      {areas.map((area) => (
        <div key={area.code} className="flex flex-col gap-2">
          <h2 className="text-lg font-medium text-black dark:text-zinc-50">
            {area.code} -- {area.title}
          </h2>
          <ul className="flex flex-col gap-2">
            {area.tasks.map((task) => {
              const pct = progressByTask[task.code]?.progress_pct ?? 0;
              return (
                <li
                  key={task.code}
                  className="flex items-center justify-between gap-4 rounded border border-black/[.08] p-3 dark:border-white/[.145]"
                >
                  <button
                    type="button"
                    onClick={() => setDetailTaskCode(task.code)}
                    className="flex flex-1 flex-col gap-1 text-left"
                  >
                    <span className="text-sm text-black dark:text-zinc-50">
                      {task.code} -- {task.title}
                    </span>
                    <div className="h-2 w-full rounded bg-black/[.06] dark:bg-white/[.1]">
                      <div
                        className="h-2 rounded bg-emerald-500"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                    <span className="text-xs text-zinc-500">{pct}% -- click for details</span>
                  </button>
                  <div className="flex shrink-0 gap-2">
                    <button
                      onClick={() => startSession(task.code, "tutor")}
                      disabled={startingTask === `${task.code}:tutor`}
                      className="h-9 rounded-full bg-foreground px-4 text-sm text-background disabled:opacity-50"
                    >
                      {startingTask === `${task.code}:tutor` ? "Starting..." : "Tutor"}
                    </button>
                    <button
                      onClick={() => startSession(task.code, "checkride")}
                      disabled={startingTask === `${task.code}:checkride`}
                      className="h-9 rounded-full border border-black/[.08] px-4 text-sm text-black disabled:opacity-50 dark:border-white/[.145] dark:text-zinc-50"
                    >
                      {startingTask === `${task.code}:checkride` ? "Starting..." : "Checkride"}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ))}

      {detailTaskCode && (
        <ProgressDetail taskCode={detailTaskCode} onClose={() => setDetailTaskCode(null)} />
      )}
    </div>
  );
}

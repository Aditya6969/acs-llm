"use client";

import { useAuth } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import { useState } from "react";
import ProgressDetail from "../progress/ProgressDetail";

type Task = { code: string; title: string };
type Area = { code: string; title: string; tasks: Task[] };
type Rating = { id: string; title: string; has_question_bank?: boolean };
type TaskProgress = {
  task_code: string;
  task_title: string;
  progress_pct: number;
  elements_touched: number;
  elements_total: number;
};

// "Private Pilot for Airplane Category Airman Certification Standards (FAA-S-ACS-6C)"
// -> "Private Pilot for Airplane Category" (heading) / "Private Pilot" (tab)
function headingTitle(title: string) {
  return title.replace(/ Airman Certification Standards.*$/, "");
}
function tabTitle(title: string) {
  return headingTitle(title).replace(/ for Airplane Category$/, "").replace(/ - Airplane$/, "");
}

export default function TaskPicker({
  ratings,
  areasByRating,
  progressByTask,
}: {
  ratings: Rating[];
  areasByRating: Record<string, Area[]>;
  progressByTask: Record<string, TaskProgress>;
}) {
  const { getToken } = useAuth();
  const router = useRouter();
  const [selectedRating, setSelectedRating] = useState<string>(ratings[0]?.id ?? "");
  const [startingTask, setStartingTask] = useState<string | null>(null);
  const [detailTaskCode, setDetailTaskCode] = useState<string | null>(null);

  const rating = ratings.find((r) => r.id === selectedRating);
  const areas = areasByRating[selectedRating] ?? [];

  async function startSession(taskCode: string, mode: "tutor" | "checkride" | "mock_oral") {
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
      <div className="flex flex-col gap-3">
        <h1 className="text-2xl font-semibold text-black dark:text-zinc-50">
          {rating ? headingTitle(rating.title) : "Checkride Prep"}
        </h1>
        <div className="flex flex-wrap items-center gap-2">
          {ratings.map((r) => (
            <button
              key={r.id}
              type="button"
              onClick={() => setSelectedRating(r.id)}
              className={`h-9 rounded-full px-4 text-sm ${
                r.id === selectedRating
                  ? "bg-foreground text-background"
                  : "border border-black/[.08] text-black dark:border-white/[.145] dark:text-zinc-50"
              }`}
            >
              {tabTitle(r.title)}
            </button>
          ))}
          {rating?.has_question_bank && areas[0]?.tasks[0] && (
            <button
              type="button"
              onClick={() => startSession(areas[0].tasks[0].code, "mock_oral")}
              disabled={startingTask === `${areas[0].tasks[0].code}:mock_oral`}
              title="A full simulated oral exam covering every Area of Operation of this rating"
              className="h-9 rounded-full border border-red-500/50 bg-red-500/5 px-4 text-sm text-red-600 disabled:opacity-50 dark:text-red-400"
            >
              {startingTask === `${areas[0].tasks[0].code}:mock_oral` ? "Starting..." : "Full Mock Oral"}
            </button>
          )}
        </div>
      </div>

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

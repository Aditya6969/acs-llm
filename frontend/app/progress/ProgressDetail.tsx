"use client";

import { useAuth } from "@clerk/nextjs";
import { useEffect, useState } from "react";

type ElementProgress = {
  element_code: string;
  kind: string;
  best_quality: string | null;
  last_quality: string | null;
  times_addressed: number;
  score: number;
  points_hit: number | null;
  points_total: number | null;
};

type TaskProgressDetail = {
  task_code: string;
  task_title: string;
  progress_pct: number;
  elements_touched: number;
  elements_total: number;
  elements: ElementProgress[];
};

const QUALITY_COLORS: Record<string, string> = {
  strong: "bg-emerald-500 text-white",
  adequate: "bg-sky-500 text-white",
  weak: "bg-amber-500 text-white",
  incorrect: "bg-red-500 text-white",
};

function QualityBadge({ quality }: { quality: string | null }) {
  if (!quality) {
    return (
      <span className="rounded-full bg-black/[.06] px-2 py-0.5 text-xs text-zinc-500 dark:bg-white/[.1]">
        not addressed
      </span>
    );
  }
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs ${QUALITY_COLORS[quality] ?? "bg-zinc-400 text-white"}`}>
      {quality}
    </span>
  );
}

export default function ProgressDetail({
  taskCode,
  onClose,
}: {
  taskCode: string;
  onClose: () => void;
}) {
  const { getToken } = useAuth();
  const [detail, setDetail] = useState<TaskProgressDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const token = await getToken();
      const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
      const res = await fetch(`${apiUrl}/progress/tasks/${taskCode}`, {
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
      });
      if (cancelled) return;
      if (!res.ok) {
        setError(`Failed to load progress: ${res.status}`);
        return;
      }
      setDetail(await res.json());
    })();
    return () => {
      cancelled = true;
    };
  }, [taskCode, getToken]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div
        className="max-h-[80vh] w-full max-w-lg overflow-y-auto rounded-xl bg-white p-6 dark:bg-zinc-900"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-medium text-black dark:text-zinc-50">
            {detail ? `${detail.task_code} -- ${detail.task_title}` : taskCode}
          </h3>
          <button onClick={onClose} className="text-sm text-zinc-500 hover:text-black dark:hover:text-white">
            close
          </button>
        </div>

        {error && <p className="text-red-500">{error}</p>}
        {!detail && !error && <p className="text-zinc-500">Loading...</p>}

        {detail && (
          <>
            <p className="mb-4 text-sm text-zinc-600 dark:text-zinc-400">
              {detail.progress_pct}% -- {detail.elements_touched}/{detail.elements_total} elements addressed
            </p>
            <ul className="flex flex-col gap-2">
              {detail.elements.map((el) => (
                <li
                  key={el.element_code}
                  className="flex flex-col gap-1 rounded border border-black/[.08] p-3 dark:border-white/[.145]"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm text-black dark:text-zinc-50">
                      [{el.element_code}] ({el.kind})
                    </span>
                    <span className="text-xs text-zinc-500">
                      {el.points_total ? `${el.points_hit}/${el.points_total} pts -- ` : ""}
                      {Math.round(el.score * 100)}% -- {el.times_addressed}x
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-zinc-500">best:</span>
                    <QualityBadge quality={el.best_quality} />
                    {el.last_quality && el.last_quality !== el.best_quality && (
                      <>
                        <span className="text-xs text-zinc-500">last:</span>
                        <QualityBadge quality={el.last_quality} />
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}

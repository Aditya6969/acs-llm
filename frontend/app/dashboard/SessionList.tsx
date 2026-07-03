"use client";

import { useAuth } from "@clerk/nextjs";
import { useState } from "react";

type ChatSession = { id: string; task_code: string; created_at: string; updated_at: string };

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export default function SessionList({ sessions: initialSessions }: { sessions: ChatSession[] }) {
  const { getToken } = useAuth();
  const [sessions, setSessions] = useState(initialSessions);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  async function deleteSession(id: string) {
    if (!confirm("Delete this session? This cannot be undone.")) return;
    setDeletingId(id);
    try {
      const token = await getToken();
      const res = await fetch(`${API_URL}/chat/sessions/${id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        throw new Error(`${res.status}: ${await res.text()}`);
      }
      setSessions((prev) => prev.filter((s) => s.id !== id));
    } catch (err) {
      alert(`Failed to delete session: ${err}`);
    } finally {
      setDeletingId(null);
    }
  }

  if (sessions.length === 0) return null;

  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-lg font-medium text-black dark:text-zinc-50">Resume a session</h2>
      <ul className="flex flex-col gap-2">
        {sessions.map((s) => (
          <li
            key={s.id}
            className="flex items-center gap-2 rounded border border-black/[.08] dark:border-white/[.145]"
          >
            <a
              href={`/chat/${s.id}`}
              className="block flex-1 p-3 hover:bg-black/[.03] dark:hover:bg-white/[.05]"
            >
              {s.task_code} -- {new Date(s.updated_at).toLocaleString()}
            </a>
            <button
              type="button"
              onClick={() => deleteSession(s.id)}
              disabled={deletingId === s.id}
              className="mr-3 shrink-0 text-xs text-red-600 underline disabled:opacity-50 dark:text-red-400"
            >
              {deletingId === s.id ? "Deleting..." : "Delete"}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

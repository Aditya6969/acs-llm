import { auth } from "@clerk/nextjs/server";
import SessionList from "./SessionList";
import TaskPicker from "./TaskPicker";

type Task = { code: string; title: string };
type Area = { code: string; title: string; tasks: Task[] };
type TaskProgress = {
  task_code: string;
  task_title: string;
  progress_pct: number;
  elements_touched: number;
  elements_total: number;
};
type ChatSession = { id: string; task_code: string; created_at: string; updated_at: string };

async function apiFetch<T>(path: string, token: string | null): Promise<T> {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  const res = await fetch(`${apiUrl}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`Backend returned ${res.status}: ${await res.text()}`);
  }
  return res.json();
}

export default async function Dashboard() {
  const { getToken } = await auth();
  const token = await getToken();

  const [areas, progress, sessions] = await Promise.all([
    apiFetch<Area[]>("/acs/areas", token),
    apiFetch<TaskProgress[]>("/progress/tasks", token),
    apiFetch<ChatSession[]>("/chat/sessions", token),
  ]);

  const progressByTask = Object.fromEntries(progress.map((p) => [p.task_code, p]));

  return (
    <div className="flex flex-col flex-1 items-center bg-zinc-50 font-sans dark:bg-black">
      <main className="flex w-full max-w-3xl flex-col gap-8 py-16 px-8">
        <h1 className="text-2xl font-semibold text-black dark:text-zinc-50">
          Instrument Rating - Airplane
        </h1>

        <TaskPicker areas={areas} progressByTask={progressByTask} />

        <SessionList sessions={sessions} />
      </main>
    </div>
  );
}

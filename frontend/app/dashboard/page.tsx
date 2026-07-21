import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import ReviewQueue from "./ReviewQueue";
import SessionList from "./SessionList";
import TaskPicker from "./TaskPicker";

type Task = { code: string; title: string };
type Area = { code: string; title: string; tasks: Task[] };
type Rating = { id: string; title: string };
type TaskProgress = {
  task_code: string;
  task_title: string;
  progress_pct: number;
  elements_touched: number;
  elements_total: number;
};
type ChatSession = { id: string; task_code: string; created_at: string; updated_at: string };
type ReviewEntry = {
  element_code: string;
  element_text: string;
  kind: string | null;
  task_code: string;
  task_title: string;
  score: number;
  best_quality: string;
  last_quality: string;
  missed_concepts: string[];
  times_addressed: number;
};
type NextTask = {
  task_code: string;
  task_title: string;
  progress_pct: number;
  elements_touched: number;
  elements_total: number;
  rating_id: string;
  rating_title: string;
} | null;
type AircraftSelection = { aircraft_profile_id: string | null };
type AircraftProfile = { id: string; display_name: string };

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

  const aircraftSelection = await apiFetch<AircraftSelection>("/aircraft/me", token);
  if (aircraftSelection.aircraft_profile_id === null) {
    redirect("/aircraft-select");
  }

  const [ratings, progress, sessions, reviewQueue, nextTask, aircraftProfiles] = await Promise.all([
    apiFetch<Rating[]>("/acs/ratings", token),
    apiFetch<TaskProgress[]>("/progress/tasks", token),
    apiFetch<ChatSession[]>("/chat/sessions", token),
    apiFetch<ReviewEntry[]>("/progress/review-queue", token),
    apiFetch<NextTask>("/progress/next", token),
    apiFetch<AircraftProfile[]>("/aircraft/profiles", token),
  ]);
  const currentAircraft = aircraftProfiles.find((p) => p.id === aircraftSelection.aircraft_profile_id);

  const areasPerRating = await Promise.all(
    ratings.map((r) => apiFetch<Area[]>(`/acs/areas?rating=${encodeURIComponent(r.id)}`, token))
  );
  const areasByRating = Object.fromEntries(ratings.map((r, i) => [r.id, areasPerRating[i]]));

  const progressByTask = Object.fromEntries(progress.map((p) => [p.task_code, p]));

  return (
    <div className="flex flex-col flex-1 items-center bg-zinc-50 font-sans dark:bg-black">
      <main className="flex w-full max-w-3xl flex-col gap-8 py-16 px-8">
        <a
          href="/aircraft-select"
          className="self-end text-xs text-zinc-500 hover:underline"
        >
          Aircraft: {currentAircraft?.display_name ?? "None"} &middot; Change
        </a>

        <ReviewQueue entries={reviewQueue} nextTask={nextTask} />

        <TaskPicker ratings={ratings} areasByRating={areasByRating} progressByTask={progressByTask} />

        <SessionList sessions={sessions} />
      </main>
    </div>
  );
}

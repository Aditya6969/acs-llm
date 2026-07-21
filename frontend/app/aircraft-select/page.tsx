import { auth } from "@clerk/nextjs/server";
import AircraftPicker from "./AircraftPicker";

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

export default async function AircraftSelect() {
  const { getToken } = await auth();
  const token = await getToken();

  const [profiles, current] = await Promise.all([
    apiFetch<AircraftProfile[]>("/aircraft/profiles", token),
    apiFetch<{ aircraft_profile_id: string | null }>("/aircraft/me", token),
  ]);

  return (
    <div className="flex flex-col flex-1 items-center bg-zinc-50 font-sans dark:bg-black">
      <main className="flex w-full max-w-xl flex-col gap-6 py-16 px-8">
        <div className="flex flex-col gap-2">
          <h1 className="text-2xl font-semibold text-black dark:text-zinc-50">What do you fly?</h1>
          <p className="text-sm text-zinc-500">
            Pick the aircraft you're training in and sessions will include questions grounded in
            its actual systems, limitations, and procedures -- not just the ACS. You can change
            this later.
          </p>
        </div>
        <AircraftPicker profiles={profiles} currentId={current.aircraft_profile_id} />
      </main>
    </div>
  );
}

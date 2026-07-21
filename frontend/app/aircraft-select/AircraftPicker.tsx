"use client";

import { useAuth } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import { useState } from "react";

type AircraftProfile = { id: string; display_name: string };

export default function AircraftPicker({
  profiles,
  currentId,
}: {
  profiles: AircraftProfile[];
  currentId: string | null;
}) {
  const { getToken } = useAuth();
  const router = useRouter();
  const [selected, setSelected] = useState<string | null>(currentId);
  const [saving, setSaving] = useState(false);

  async function choose(id: string) {
    setSelected(id);
    setSaving(true);
    try {
      const token = await getToken();
      const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
      const res = await fetch(`${apiUrl}/aircraft/me`, {
        method: "PATCH",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ aircraft_profile_id: id }),
      });
      if (!res.ok) {
        throw new Error(`${res.status}: ${await res.text()}`);
      }
      router.push("/dashboard");
      router.refresh();
    } catch (err) {
      alert(`Failed to save aircraft selection: ${err}`);
      setSaving(false);
    }
  }

  return (
    <div className="flex flex-wrap gap-2">
      {profiles.map((p) => (
        <button
          key={p.id}
          type="button"
          onClick={() => choose(p.id)}
          disabled={saving}
          className={`h-10 rounded-full px-5 text-sm disabled:opacity-50 ${
            p.id === selected
              ? "bg-foreground text-background"
              : "border border-black/[.08] text-black dark:border-white/[.145] dark:text-zinc-50"
          }`}
        >
          {p.display_name}
        </button>
      ))}
    </div>
  );
}

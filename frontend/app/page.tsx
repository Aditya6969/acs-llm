import { SignInButton, SignUpButton, Show, UserButton } from "@clerk/nextjs";
import Link from "next/link";

export default function Home() {
  return (
    <div className="flex flex-col flex-1 items-center justify-center bg-zinc-50 font-sans dark:bg-black">
      <main className="flex flex-1 w-full max-w-3xl flex-col items-center justify-center gap-8 py-32 px-16">
        <h1 className="text-3xl font-semibold tracking-tight text-black dark:text-zinc-50">
          ACS Readiness
        </h1>

        <Show when="signed-out">
          <div className="flex gap-4">
            <SignInButton mode="modal">
              <button className="h-11 rounded-full bg-foreground px-6 text-background">
                Sign in
              </button>
            </SignInButton>
            <SignUpButton mode="modal">
              <button className="h-11 rounded-full border border-solid border-black/[.08] px-6 dark:border-white/[.145]">
                Sign up
              </button>
            </SignUpButton>
          </div>
        </Show>

        <Show when="signed-in">
          <div className="flex items-center gap-4">
            <UserButton />
            <Link href="/dashboard" className="underline">
              Go to dashboard
            </Link>
          </div>
        </Show>
      </main>
    </div>
  );
}

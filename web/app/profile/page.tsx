import Link from "next/link";
import { api } from "@/lib/api";
import { AgentProfile } from "@/components/AgentProfile";

export const dynamic = "force-dynamic";

export default async function ProfilePage() {
  // Server-rendered first paint; everything interactive lives in the client
  // component. A failure here must not 500 the page -- the profile is additive.
  const initial = await api.currentAgent().catch(() => ({ agent: null }));

  return (
    <main className="flex-1">
      <header className="sticky top-0 z-20 border-b border-line bg-background/85 backdrop-blur-md">
        <div className="mx-auto flex w-full max-w-5xl items-center gap-3 px-4 py-3.5 sm:px-6">
          <Link
            href="/properties"
            className="inline-flex items-center gap-1.5 text-[13px] text-muted transition-colors hover:text-foreground"
          >
            <span aria-hidden>←</span>
            <span className="hidden sm:inline">Back to listings</span>
            <span className="sm:hidden">Back</span>
          </Link>
          <span aria-hidden className="text-line">
            /
          </span>
          <span className="text-[13px] font-medium">Your profile</span>
        </div>
      </header>

      <div className="mx-auto w-full max-w-5xl px-4 py-6 sm:px-6 sm:py-8">
        <AgentProfile initial={initial.agent} />
      </div>
    </main>
  );
}

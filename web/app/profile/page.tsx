import Link from "next/link";
import { api } from "@/lib/api";
import { AgentProfile } from "@/components/AgentProfile";

export const dynamic = "force-dynamic";

export default async function ProfilePage({ searchParams }: PageProps<"/profile">) {
  const { agent: requested } = await searchParams;
  const ids = Array.isArray(requested) ? [...new Set(requested)].filter(Boolean) : requested ? [requested] : [];
  const panels = await Promise.allSettled(
    ids.length ? ids.map((id) => api.currentAgent(id)) : requested === undefined ? [api.currentAgent()] : [],
  );
  const initial = panels.flatMap((panel) => panel.status === "fulfilled" && panel.value.agent ? [panel.value.agent] : []);

  return (
    <main className="flex min-h-dvh flex-1 flex-col">
      <header className="sticky top-0 z-20 border-b border-line bg-background/85 backdrop-blur-md">
        <div className="mx-auto flex h-[var(--header-h)] w-full max-w-[1400px] items-center gap-3 px-4 sm:px-6 lg:px-8">
          <Link
            href="/"
            className="-mx-2 inline-flex items-center gap-1.5 self-stretch px-2 text-meta text-muted transition-colors hover:text-foreground"
          >
            <span aria-hidden>←</span>
            <span className="hidden sm:inline">Back to listings</span>
            <span className="sm:hidden">Back</span>
          </Link>
          <span aria-hidden className="text-line">
            /
          </span>
          <span className="text-meta font-medium">Agent profiles</span>
        </div>
      </header>

      {/*
       * A 1400 px ceiling so the campaign workspace can lay out three regions on
       * a wide screen; prose panels inside cap their own measure so nothing
       * stretches to the full width.
       */}
      <div className="mx-auto w-full max-w-[1400px] px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <AgentProfile initial={initial} unavailable={ids.length > initial.length} />
      </div>
    </main>
  );
}

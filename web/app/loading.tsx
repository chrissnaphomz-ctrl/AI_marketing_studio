/**
 * A route-level skeleton. It matches the page shell's gutters and panel rhythm
 * so the first paint does not jump when the server component resolves.
 */
export default function Loading() {
  return (
    <main className="flex min-h-dvh flex-1 flex-col" aria-busy="true" aria-live="polite">
      <div className="mx-auto w-full max-w-[1400px] px-4 py-8 sm:px-6 lg:px-8">
        <p className="sr-only">Loading…</p>
        <div className="shimmer h-3 w-24 rounded" />
        <div className="shimmer mt-3 h-8 w-64 max-w-full rounded" />
        <div className="mt-8 grid gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
          <div className="panel h-64 p-4">
            <div className="shimmer h-3 w-full rounded" />
            <div className="shimmer mt-3 h-3 w-2/3 rounded" />
          </div>
          <div className="panel h-64 p-4">
            <div className="shimmer h-3 w-1/2 rounded" />
            <div className="shimmer mt-3 h-3 w-full rounded" />
            <div className="shimmer mt-3 h-3 w-3/4 rounded" />
          </div>
        </div>
      </div>
    </main>
  );
}

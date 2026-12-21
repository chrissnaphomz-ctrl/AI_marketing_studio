import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { StudioTabs } from "@/components/StudioTabs";
import { StatusChip } from "@/components/ui";
import type { ListingDetail } from "@/lib/types";

export const dynamic = "force-dynamic";

function money(value: number | null) {
  if (!value) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

function num(value: number | null, suffix = "") {
  return value === null || value === undefined ? "—" : `${value.toLocaleString()}${suffix}`;
}

export default async function ListingPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;

  let listing: ListingDetail;
  try {
    listing = await api.listing(id);
  } catch (err) {
    // Only a genuinely missing listing is a 404; anything else should be loud.
    if (err instanceof ApiError && /not found/i.test(err.message)) notFound();
    throw err;
  }

  const p = listing.property;
  const hero = listing.photos[0];
  const facts: Array<[string, string]> = [
    ["Beds", num(p.beds)],
    ["Baths", p.bathsText ?? num(p.baths)],
    ["Living", num(p.sqft, " sqft")],
    ["Lot", num(p.lotSqft, " sqft")],
    ["Built", num(p.yearBuilt)],
    ["Type", p.propertySubType ?? "—"],
  ];

  return (
    <main className="flex min-h-dvh flex-1 flex-col">
      <header className="border-b border-line">
        <div className="mx-auto flex w-full max-w-[1400px] flex-col gap-1.5 px-4 py-3 sm:flex-row sm:items-center sm:gap-4 sm:px-6 sm:py-4 lg:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <Link
              href="/"
              className="inline-flex min-h-11 shrink-0 items-center text-meta text-muted transition-colors hover:text-foreground"
            >
              ← New search
            </Link>
            <span aria-hidden className="text-line">
              /
            </span>
            <span className="truncate text-meta">{p.address.full || listing.listingId}</span>
          </div>
          <span className="flex flex-wrap items-center gap-2 sm:ml-auto">
            {p.status && <StatusChip tone="good">{p.status}</StatusChip>}
            <span className="font-mono text-meta text-muted">
              MLS {p.mlsNumber ?? p.listingId}
            </span>
          </span>
        </div>
      </header>

      <div className="mx-auto grid w-full max-w-[1400px] grid-cols-1 gap-5 px-4 py-5 sm:px-6 lg:grid-cols-[360px_minmax(0,1fr)] lg:gap-6 lg:px-8 lg:py-6">
        <aside className="min-w-0 space-y-4 xl:sticky xl:top-[calc(var(--header-h)+16px)] xl:max-h-[calc(100dvh-var(--header-h)-32px)] xl:self-start xl:overflow-y-auto xl:pr-1 xl:scroll-thin">
          <div className="panel overflow-hidden">
            <div className="aspect-[4/3] bg-card2">
              {hero ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={hero.editedUrl ?? hero.url}
                  alt={p.address.full}
                  width={800}
                  height={600}
                  className="h-full w-full object-cover"
                />
              ) : null}
            </div>
            <div className="space-y-4 p-4 sm:p-5">
              <div>
                <div className="text-title font-semibold tracking-tight tabular-nums">
                  {money(p.listPrice)}
                </div>
                <div className="mt-1 text-body text-muted">{p.address.line}</div>
                <div className="text-body text-muted">
                  {[p.address.city, p.address.state, p.address.zip]
                    .filter(Boolean)
                    .join(" ")}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 [&>div]:min-w-0 min-[360px]:grid-cols-3">
                {facts.map(([label, value]) => (
                  <div key={label} className="panel-2 px-2 py-2">
                    <div className="text-eyebrow tracking-wide text-muted uppercase">
                      {label}
                    </div>
                    <div className="mt-0.5 font-mono text-meta tabular-nums">{value}</div>
                  </div>
                ))}
              </div>

              <div className="space-y-1 text-meta text-muted">
                {p.neighborhood && <div>Neighborhood: {p.neighborhood}</div>}
                {p.agent.name && <div>Agent: {p.agent.name}</div>}
                {p.photoCount ? <div>{p.photoCount} photos on the MLS</div> : null}
              </div>

              {p.mlsUrl && (
                <a
                  href={p.mlsUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex min-h-11 items-center text-meta text-accent hover:underline lg:min-h-0"
                >
                  Open the MLS listing ↗
                </a>
              )}
            </div>
          </div>

          {p.features.length > 0 && (
            <div className="panel p-4 sm:p-5">
              <div className="mb-3 text-eyebrow tracking-[0.14em] text-muted uppercase">
                MLS facts
              </div>
              <dl className="space-y-1.5">
                {p.features.slice(0, 12).map((feature) => (
                  <div
                    key={feature.label}
                    className="flex items-baseline gap-4 text-meta"
                  >
                    <dt className="w-[88px] shrink-0 text-muted">{feature.label}</dt>
                    <dd className="min-w-0 flex-1 text-right break-words">
                      {feature.value}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          )}
        </aside>

        <StudioTabs listing={listing} />
      </div>
    </main>
  );
}

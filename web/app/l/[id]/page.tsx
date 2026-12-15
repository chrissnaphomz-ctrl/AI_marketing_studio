import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { StudioTabs } from "@/components/StudioTabs";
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
    <main className="flex-1">
      <header className="border-b border-line">
        <div className="mx-auto flex w-full max-w-[1400px] items-center gap-4 px-6 py-4">
          <Link href="/properties" className="text-sm text-muted transition-colors hover:text-foreground">
            ← New search
          </Link>
          <span className="text-line">/</span>
          <span className="truncate text-sm">{p.address.full || listing.listingId}</span>
          <span className="ml-auto flex items-center gap-2">
            {p.status && (
              <span className="rounded-full border border-good/40 bg-good/10 px-2.5 py-0.5 text-[11px] text-good">
                {p.status}
              </span>
            )}
            <span className="font-mono text-[11px] text-muted">
              MLS {p.mlsNumber ?? p.listingId}
            </span>
          </span>
        </div>
      </header>

      <div className="mx-auto grid w-full max-w-[1400px] grid-cols-1 gap-5 px-6 py-6 lg:grid-cols-[360px_minmax(0,1fr)]">
        <aside className="space-y-4">
          <div className="panel overflow-hidden">
            <div className="aspect-[4/3] bg-card2">
              {hero ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={hero.editedUrl ?? hero.url}
                  alt={p.address.full}
                  className="h-full w-full object-cover"
                />
              ) : null}
            </div>
            <div className="space-y-4 p-4">
              <div>
                <div className="text-2xl font-semibold tracking-tight">
                  {money(p.listPrice)}
                </div>
                <div className="mt-1 text-sm text-muted">
                  {p.address.line}
                </div>
                <div className="text-sm text-muted">
                  {[p.address.city, p.address.state, p.address.zip]
                    .filter(Boolean)
                    .join(" ")}
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2 [&>div]:min-w-0">
                {facts.map(([label, value]) => (
                  <div key={label} className="panel-2 px-2 py-2">
                    <div className="text-[10px] tracking-wide text-muted uppercase">
                      {label}
                    </div>
                    <div className="mt-0.5 text-xs">{value}</div>
                  </div>
                ))}
              </div>

              <div className="space-y-1 text-xs text-muted">
                {p.neighborhood && <div>Neighborhood: {p.neighborhood}</div>}
                {p.agent.name && <div>Agent: {p.agent.name}</div>}
                {p.photoCount ? <div>{p.photoCount} photos on the MLS</div> : null}
              </div>

              {p.mlsUrl && (
                <a
                  href={p.mlsUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="block text-xs text-accent hover:underline"
                >
                  Open the MLS listing ↗
                </a>
              )}
            </div>
          </div>

          {p.features.length > 0 && (
            <div className="panel p-4">
              <div className="mb-3 text-[10px] tracking-widest text-muted uppercase">
                MLS facts
              </div>
              <dl className="space-y-1.5">
                {p.features.slice(0, 12).map((feature) => (
                  <div
                    key={feature.label}
                    className="flex items-baseline gap-4 text-xs"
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

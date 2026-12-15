export type Address = {
  line: string | null;
  city: string | null;
  state: string | null;
  zip: string | null;
  county: string | null;
  full: string;
};

export type Property = {
  listingId: string;
  mlsNumber: string | null;
  status: string | null;
  listPrice: number | null;
  pricePerSqFt: number | null;
  daysOnMarket: number | null;
  address: Address;
  beds: number | null;
  baths: number | null;
  bathsText: string | null;
  sqft: number | null;
  lotSqft: number | null;
  lotAcres: number | null;
  yearBuilt: number | null;
  propertyType: string | null;
  propertySubType: string | null;
  neighborhood: string | null;
  subdivision: string | null;
  stories: number | null;
  garageSpaces: number | null;
  hasPool: boolean;
  latitude: number | null;
  longitude: number | null;
  publicRemarks: string;
  features: Array<{ label: string; value: string }>;
  taxAmount: number | null;
  schools: {
    elementary: string | null;
    middle: string | null;
    high: string | null;
    district: string | null;
  };
  agent: { name: string | null; email: string | null; phone: string | null };
  office: { name: string | null };
  photoCount: number | null;
  mlsUrl: string | null;
  openHouses: unknown[];
  rawFeatures: Record<string, unknown>;
};

export type Photo = {
  id: string;
  idx: number;
  url: string;
  editedUrl: string | null;
  editPrompt: string | null;
  width: number | null;
  height: number | null;
  /** The file the reel cuts from: the edit, or the original if the edit is unusable. */
  cutUrl: string;
  /** Floor plan / annotated aerial / swatch collage — sinks to the end of the pick. */
  graphic: boolean;
};

export type FairHousingEdit = {
  original: string;
  replacement: string;
  category: string;
  reason: string;
};

export type CopyResult = {
  draft: string;
  safeText: string;
  edits: FairHousingEdit[];
  tone: string;
  model: string;
};

export type ReelScene = {
  line: string;
  sub: string;
  photoId: string;
  at: number;
};

export type Reel = {
  id: string;
  format: string;
  music: string;
  musicLabel: string;
  hook: string;
  caption: string;
  model: string;
  width: number;
  height: number;
  seconds: number;
  videoUrl: string;
  posterUrl: string;
  createdAt: number;
  scenes: ReelScene[];
};

export type ListingDetail = {
  listingId: string;
  property: Property;
  meta: { match?: string; candidates?: number; off_target?: number };
  photos: Photo[];
  copy: {
    listing_id: string;
    tone: string;
    draft: string;
    safe_text: string;
    edits: FairHousingEdit[];
    model: string;
    created_at: number;
  } | null;
  jobs: JobSummary[];
  reel: Reel | null;
};

export type JobSummary = {
  id: string;
  kind: string;
  status: string;
  photo_id: string | null;
  error: string | null;
  created_at: number;
  updated_at: number;
};

// A job result is one of three things, and the shape is decided by `kind`
// and `status`: an image-edit payload, reel progress while rendering
// ({stage, progress}), or the finished reel payload itself.
export type JobResult = {
  path?: string;
  bytes?: number;
  width?: number;
  height?: number;
  prompt?: string;
  quality?: string;
  url?: string;
  editedUrl?: string;
  photoId?: string;
  idx?: number;
  stage?: string;
  progress?: number;
  /** Set by `agent_enrich` jobs only: the profile as it stands when the job ends. */
  agent?: AgentPayload | null;
} & Partial<Reel>;

export type Job = {
  id: string;
  kind: string;
  status: "queued" | "running" | "done" | "failed";
  photoId: string | null;
  error: string | null;
  result: JobResult | null;
  createdAt: number;
  updatedAt: number;
};

export type RecentListing = {
  id: string;
  address: string | null;
  headline: string | null;
  created_at: number;
  thumb: string | null;
};

// ---------------------------------------------------------------------------
// Agent profile
// ---------------------------------------------------------------------------

export type AgentCandidate = {
  name: string;
  mlsCode: string;
  mlsCodes: string[];
  boards: string[];
  listingSideCount: number;
  buyerSideCount: number;
  brokerage: string | null;
  city: string | null;
  state: string | null;
  zip: string | null;
  phone: string | null;
  score: number;
};

export type AgentPortfolio = {
  matchedKey: "email" | "mls_code" | "phone" | null;
  counts: { seller: number | null; buyer: number | null } | null;
  /** Sides whose count is a lower bound (sampled, not a headline figure). */
  floors?: Array<"seller" | "buyer">;
  stats: {
    medianSoldPrice: number | null;
    priceRange: [number, number] | null;
    medianDom: number | null;
    sampleSize: number;
  };
  recentClosings: Array<{
    address: string;
    city: string;
    state?: string | null;
    soldPrice: number | null;
    soldDate: string | null;
    beds: number | null;
    baths: number | null;
    sqft: number | null;
    side: "seller" | "buyer";
  }>;
  agentNames: string[];
  boards: string[];
  warnings: string[];
  callsMade: number;
};

/** Every field is `null` when the source was NOT CHECKED — never 0/"none". */
export type AgentSocial = {
  website: string | null;
  websiteKind: "personal" | "profile" | null;
  instagramHandle: string | null;
  instagramFollowers: number | null;
  instagramPosts30d: number | null;
  instagramPosts30dIsFloor: boolean | null;
  instagramEngagementRate: number | null;
  instagramLastPostAt: string | null;
  tiktokHandle: string | null;
  tiktokFollowers: number | null;
  facebookUrl: string | null;
  facebookFollowers: number | null;
  linkedinUrl: string | null;
  activeAdCount: number | null;
  adLinks: string[];
  failures: Array<{ source: string; reason: string }>;
  notes?: Record<string, string>;
  references?: Array<{
    title: string;
    url: string;
    host: string;
    kind: string;
    snippet: string;
    sources: string[];
  }>;
};

/**
 * The cited public-record write-up. `answer` is Markdown whose [S1] markers
 * are already links; `sources` is what those markers point at.
 *
 * `failed` and `unattributed` are the honesty fields: a page that could not be
 * read, and a page that named the agent but nothing else about them (a
 * namesake). Neither is an absence of record, and the UI says so.
 */
export type AgentDossier = {
  answer: string;
  sources: Array<{
    id: string;
    url: string;
    title: string;
    host: string;
    publishedAt: string | null;
  }>;
  queries: string[];
  searched: number;
  read: number;
  fetched: number;
  failed: Array<{ url: string; reason: string }>;
  unattributed: Array<{ url: string; title: string }>;
  model: string;
};

export type AgentPayload = {
  id: string;
  name: string;
  email: string | null;
  phone: string | null;
  mlsCode: string | null;
  mlsCodes: string[];
  brokerage: string | null;
  city: string | null;
  state: string | null;
  zip: string | null;
  boards: string[];
  listingSideCount: number | null;
  buyerSideCount: number | null;
  portfolio: AgentPortfolio | null;
  social: AgentSocial | null;
  dossier: AgentDossier | null;
  mlsFetchedAt: number | null;
  socialFetchedAt: number | null;
  dossierFetchedAt: number | null;
  mlsError: string | null;
  socialError: string | null;
  dossierError: string | null;
  isCurrent: boolean;
};

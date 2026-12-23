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
  asset?: SkillGeneratedAsset;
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

// ---------------------------------------------------------------------------
// 14-day campaign (docs/CAMPAIGN-CONTRACT.md)
//
// The one rule that shapes every type below: `null` is "not checked", `0` is
// "checked and genuinely zero". Nothing here defaults one into the other.
// ---------------------------------------------------------------------------

export type CampaignObjective = "visibility" | "recognition" | "inquiries";
export type CampaignProduction = "on-camera" | "voiceover" | "text-only";
export type CampaignFormat = "reel" | "carousel" | "story" | "static" | "work";
export type ChannelId =
  | "instagram"
  | "facebook"
  | "youtube"
  | "tiktok"
  | "linkedin"
  | "email"
  | "in-person";
export type PlacementStatus = "suggested" | "ready" | "copied" | "posted";
export type CampaignDayStatus = "planned" | "done" | "skipped";
export type PreviewStatus =
  | "none"
  | "queued"
  | "rendering"
  | "ready"
  | "stale"
  | "failed";
export type ChannelAuditStatus =
  | "confirmed"
  | "unverified"
  | "could-not-check"
  | "no-account"
  | "no-posts"
  | "team-account";
export type Confidence = "high" | "medium" | "low";

export type CampaignSettings = {
  objective: CampaignObjective;
  audience: string;
  area: string;
  channels: ChannelId[];
  primaryChannel: ChannelId;
  secondaryChannel: ChannelId | null;
  extraChannels: ChannelId[];
  dailyMinutes: number;
  recordingBlockMinutes: number;
  production: CampaignProduction;
  /** ISO local date, YYYY-MM-DD. */
  startDate: string;
  /** IANA zone name, e.g. America/Chicago. */
  timeZone: string;
  /** Keyed by channel ("instagram", "facebook", "website"). */
  handles: Record<string, string>;
  notes: string;
};

export type ChannelAudit = {
  /** A channel id, or "website" — the audit is not limited to social. */
  channel: string;
  label: string;
  status: ChannelAuditStatus;
  handle: string;
  url: string;
  match: string;
  sampleSize: number | null;
  lastChecked: string;
  observed: string;
  strength: string;
  gap: string;
  confidence: Confidence;
  nextAction: string;
  sources: Array<{ title: string; url: string }>;
  missing: string[];
};

export type CampaignAudit = {
  summary: string;
  bottleneck: string;
  action: string;
  confidence: Confidence;
  channels: ChannelAudit[];
  unknowns: string[];
  assumptions: string[];
  evidence: Array<{ label: string; source: string }>;
};

export type CampaignStrategy = {
  audience: string;
  area: string;
  promise: string;
  primaryChannel: ChannelId;
  secondaryChannel: ChannelId | null;
  offer: { name: string; deliverable: string; keyword: string };
  successMetric: { metric: string; how: string; review: string };
  effort: string;
  deferred: string[];
  why: string;
};

export type CampaignScene = {
  id: string;
  /** Seconds into the reel, as the planner wrote it ("0-3"). */
  at: string;
  spoken: string;
  overlay: string;
  shot: string;
};

export type ReelCreative = {
  type: "reel";
  hook: string;
  cover: string;
  cta: string;
  scenes: CampaignScene[];
  alternativeVisual: string;
};

export type CarouselSlide = {
  id: string;
  headline: string;
  body: string;
  imageNote: string;
};

export type CarouselCreative = {
  type: "carousel";
  cover: string;
  slides: CarouselSlide[];
  finalAction: string;
  caption: string;
};

export type StoryFrame = {
  id: string;
  text: string;
  sticker: string;
  fallback: string;
};

export type StoryCreative = { type: "story"; frames: StoryFrame[] };

export type StaticCreative = {
  type: "static";
  headline: string;
  body: string;
  imageDirection: string;
  caption: string;
};

export type WorkCreative = {
  type: "work";
  steps: Array<{ id: string; text: string }>;
  successSignal: string;
  destination: string;
};

export type Creative =
  | ReelCreative
  | CarouselCreative
  | StoryCreative
  | StaticCreative
  | WorkCreative;

/** One channel's copy for one day. The status is the agent's own record. */
export type Placement = {
  id: string;
  channel: ChannelId;
  /** Local HH:MM posting time. */
  time: string;
  caption: string;
  title: string;
  action: string;
  status: PlacementStatus;
};

/** The preview summary stored on the day itself (a subset of DayPreview). */
export type PreviewRecord = {
  previewId: string | null;
  status: PreviewStatus;
  videoUrl: string | null;
  posterUrl: string | null;
  seconds: number | null;
  width: number | null;
  height: number | null;
  fingerprint: string | null;
  createdAt: number | null;
  error: string | null;
};

export type PreviewCard = { label: string; headline: string; overlay: string };

/** GET .../days/{dayId}/preview → `{preview}`. */
export type DayPreview = {
  previewId: string | null;
  status: PreviewStatus;
  mode: string | null;
  label: string | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  seconds: number | null;
  videoUrl: string | null;
  posterUrl: string | null;
  fingerprint: string | null;
  createdAt: number | null;
  cards: PreviewCard[];
  error: string | null;
};

export type CampaignDay = {
  id: string;
  day: number;
  /** ISO local date. */
  date: string;
  weekday: string;
  minutes: number;
  kind: string;
  format: CampaignFormat;
  objective: string;
  rationale: string;
  rationaleKind: "evidence" | "hypothesis";
  evidence: Array<{ label: string; ref: string }>;
  prepare: {
    location: string;
    props: string[];
    shots: string[];
    permission: string;
    noFootage: string;
    reusedFrom: number | null;
  };
  creative: Creative;
  placements: Placement[];
  followUp: {
    publicReply: string;
    privateReply: string;
    resource: string;
    question: string;
  };
  checklist: Array<{ id: string; text: string; done: boolean }>;
  status: CampaignDayStatus;
  /** Path prefixes whose text a revision may not rewrite ("creative"). */
  locked: string[];
  preview: PreviewRecord;
};

/** One row of manual results. Every metric stays null when it was not looked at. */
export type MetricRow = {
  channel: ChannelId;
  postId: string;
  hoursLive: number | null;
  reach: number | null;
  nonFollowerReach: number | null;
  watchTimeSeconds: number | null;
  saves: number | null;
  shares: number | null;
  profileVisits: number | null;
  follows: number | null;
  inquiries: number | null;
  notes: string;
};

export type Checkpoint = {
  day: number;
  /** Epoch seconds. */
  at: number;
  observations: string;
  metrics: MetricRow[];
};

/** One like-for-like comparison the server made. `rate` is null on a zero base. */
export type MetricDelta = {
  channel: ChannelId;
  postId: string;
  metric: string;
  current: number;
  baseline: number | null;
  delta: number | null;
  rate: number | null;
  note: string;
};

export type ProposalChange = {
  /** A path into `campaign`; integer steps index into `days`. */
  path: Array<string | number>;
  current: unknown;
  proposed: unknown;
  label: string;
  reason: string;
  locked: boolean;
};

export type Proposal = {
  id: string;
  at: number;
  forDay: number;
  observation: string;
  hypothesis: string;
  evidence: Array<{ label: string; source: string }>;
  changes: ProposalChange[];
  affectedDays: number[];
  note: string;
};

export type CampaignProgress = {
  daysDone: number;
  daysSkipped: number;
  daysTotal: number;
  tasksDone: number;
  tasksTotal: number;
};

export type Campaign = {
  schemaVersion: number;
  campaignId: string;
  agentId: string;
  agentName: string;
  revision: number;
  generatedAt: number | null;
  updatedAt: number | null;
  settings: CampaignSettings;
  audit: CampaignAudit;
  strategy: CampaignStrategy;
  days: CampaignDay[];
  milestones: Array<{ day: number; label: string; date: string }>;
  checkpoints: Checkpoint[];
  revisions: unknown[];
  proposal: Proposal | null;
};

/** POST .../campaign — either a job to poll or an already-cached campaign. */
export type CampaignBuild = {
  jobId?: string | null;
  campaign?: Campaign | null;
  status?: string;
  mode?: string;
  reused?: boolean;
  cached?: boolean;
};

/** GET .../days/{dayId}/preview also reports an in-flight render. */
export type PreviewLookup = {
  preview: DayPreview;
  jobId: string | null;
  jobStatus: string | null;
};

/** POST .../campaign/proposal/apply reports what it did with each path. */
export type ProposalApply = {
  campaign: Campaign;
  applied?: Array<{ path: string; value: unknown }>;
  skipped?: Array<{ path: string; reason: string }>;
};

// --------------------------------------------------------------------------- //
// seven-day skill plan (docs/SKILLS-ORCHESTRATOR.md, ADR-006)
// --------------------------------------------------------------------------- //

export type SkillPlacement = {
  channel: string;
  time: string;
  caption: string;
  cta: string;
};

export type SkillScene = {
  at: string;
  spoken: string;
  overlay: string;
  visual: string;
  videoPrompt: string;
  negative?: string;
};

export type SkillCreative = {
  reel?: {
    hook: string;
    runtimeSeconds?: number;
    scenes: SkillScene[];
    voiceover?: { tone?: string; pace?: string; notes?: string[] };
    assembly?: string;
  };
  carousel?: {
    cover: string;
    slides: { n: number; headline: string; body: string; imagePrompt: string }[];
    finalAction: string;
  };
  story?: {
    frames: { n: number; text: string; sticker: string; visual: string; videoPrompt: string }[];
  };
  static?: { headline: string; body: string; imagePrompt: string; negative?: string };
};

export type SkillGeneratedAsset = {
  id: string;
  pieceId: string;
  label: string;
  kind: "image";
  format: string;
  aspect: string;
  imageUrl: string;
  width: number;
  height: number;
  model: string;
  prompt: string;
  createdAt: number;
};

export type SkillDay = {
  day: number;
  date: string;
  weekday: string;
  concept: string;
  format: string;
  objective: string;
  topic: string;
  rationale: string;
  evidence: string[];
  minutes: number;
  creative: SkillCreative | null;
  media: { id: string; kind: string; aspect: string; seconds?: number; prompt?: string; note?: string }[];
  placements: SkillPlacement[];
  followUp?: { publicReply?: string; privateReply?: string; question?: string };
  checklist: string[];
  /** GPT Image outputs generated automatically for this day's non-reel pieces. */
  generatedMedia?: SkillGeneratedAsset[];
};

export type SkillSlot = {
  day: number;
  concept: string;
  format: string;
  objective: string;
  cta: string;
  properties?: string[];
};

export type SkillSequence = {
  name: string;
  trigger: string;
  goal: string;
  timing?: string;
  exit?: string;
  length?: number;
  emails: {
    n: number;
    purpose?: string;
    send?: string;
    subject: string;
    preview: string;
    body: string;
    cta?: string;
  }[];
  metrics?: string[];
};

export type SkillCampaign = {
  schemaVersion: string;
  campaign: {
    id: string;
    agentId: string;
    agentName: string;
    brokerage: string;
    generatedAt: string;
    objective: string;
    area: string;
    startDate: string;
    endDate: string;
    timeZone: string;
    postingDays: number;
    restDays: { date: string; reason: string }[];
    channels: string[];
    totalMinutes: number;
  };
  roster: {
    roster: { skill: string; stage: string; reason: string }[];
    skipped: { skill: string; reason: string }[];
  };
  context: {
    audience: string;
    positioning: string;
    voice: string[];
    proofPoints: string[];
    bannedClaims: string[];
    offer?: { name?: string; deliverable?: string };
  };
  outline: SkillSlot[];
  sequences: SkillSequence[];
  days: SkillDay[];
  mediaGeneration?: {
    status: "generating" | "ready" | "partial";
    automatic: boolean;
    /** Pieces this automatic pass asked for (one per day when `leadOnly`). */
    attempted: number;
    /** Every piece the plan could illustrate; extras are generated per piece. */
    required?: number;
    leadOnly?: boolean;
    generated: number;
    failures: { day: number; pieceId: string; error: string }[];
    model: string;
    startedAt: number;
    completedAt: number | null;
  };
  playbooks: {
    playbooks: {
      channel: string;
      account: string;
      cadence: string;
      formats: string[];
      rules: string[];
      limits?: { captionChars?: number; hashtags?: number; hookVisibleChars?: number };
      firstWeek: string[];
      avoid: string[];
    }[];
    weeklyRoutine?: string[];
  };
  qa: {
    passed: boolean;
    attempts: { attempt: number; failingDays: number[]; issues?: Record<string, { path: string; message: string }[]> }[];
    stage?: "context" | "outline" | "sequence" | "playbooks";
    issues?: string[];
    contextAttempts?: { attempt: number; issues: string[] }[];
    outlineAttempts?: { attempt: number; issues: string[] }[];
    sequenceAttempts?: { attempt: number; issues: string[] }[];
    playbookAttempts?: { attempt: number; issues: string[] }[];
    regenerated?: number[];
    validatedAfterFinalRepair?: boolean;
    reviewedBy?: string;
    reviewError?: string;
    model?: string;
  };
};

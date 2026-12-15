# Product transformation contracts

Branch: `feat/complete-ai-marketing-studio`. No pushes. Lead owns commits. Preserve pre-existing CLAUDE.md, claude/, image.png. No new dependencies, providers, fonts, tools, credentials or paid requests during development. Existing generation remains explicit. All fixtures must be fictional, visibly labelled and separated from live data.

## Architecture and ownership

New experience lives at `/workspace` with `/workspace/[tool]` routes and `/demo` entry. Preserve `/profile`, `/l/[id]` and existing APIs. Home `/` becomes dashboard with MLS lookup accessible via Properties. Existing studios remain linked and working.

Lead owns: api/app.py integration, web/lib/workspace-types.ts, web/lib/workspace-api.ts, docs/IMPLEMENTATION-studio.md, commits and final checks. Shared legacy types/API/store remain unchanged unless lead integrates.

Design agent owns: web/components/workspace/WorkspaceShell.tsx, WorkspaceDashboard.tsx, workspace.css, web/app/workspace/layout.tsx, web/app/workspace/page.tsx, web/app/page.tsx (preserve lookup via a new /properties route). No global legacy CSS changes unless necessary.
Backend foundation agent owns: api/workspace.py (APIRouter /api/workspace), api/workspace_store.py (SQLite tables via existing config.DB_PATH), api/workspace_demo.py, tests/test_workspace.py. Other agents create their own backend routers and modules, not workspace.py.
Brand agent owns: web/components/workspace/BrandStudio.tsx and AgentStudio.tsx; api/workspace_brand.py if needed.
Property agent owns: web/components/workspace/PropertyStudio.tsx, ContentStudio.tsx, WebsiteStudio.tsx; api/workspace_content.py.
Creative agent owns: web/components/workspace/DesignStudio.tsx, PhotoWorkspace.tsx; api/workspace_creative.py if needed.
Video agent owns: web/components/workspace/VideoWorkspace.tsx; api/workspace_video.py; may extend api/video.py without breaking callers.
Campaign agent owns: api/workspace_campaign.py, web/components/workspace/CampaignStudio.tsx, SnappyAssistant.tsx; no shared router edits.
Calendar/intelligence agent owns: web/components/workspace/CalendarStudio.tsx, InsightsStudio.tsx, AssetLibrary.tsx; api/workspace_planning.py if needed.
Seller/demo agent owns: web/components/workspace/SellerPresentation.tsx, DemoGuide.tsx; api/workspace_presentations.py; fictional locally drawn media if needed. Coordinate seed requirements with foundation, don't copy private real customer data.
QA agent read-only until assigned fixes. Routes /workspace/[tool]/page.tsx integrated by lead after components exist.

## Shared types and storage

All IDs strings, dates ISO strings, optional facts null not zero. BrandKit: {id,name,direction,primary,secondary,accent,headingFont,bodyFont,tagline,tone,agentName,brokerage,email,phone,logoUrl,headshotUrl,updatedAt}. Allowed font stacks only local/system.
WorkspaceProperty: {id,listingId:null|string,address,city,state,price:null|number,beds:null|number,baths:null|number,sqft:null|number,status,description,features:string[],photos:WorkspacePhoto[],openHouse:null|string,isDemo:boolean}. WorkspacePhoto {id,url,originalUrl,editedUrl:null|string,disclosure:null|string,versions?:...}. Do not put private remarks in these records.
Campaign: {id,name,agentId:null|string,propertyId:null|string,brandKitId,objective,direction,language:'en'|'es',channels:string[],duration:number,cta,brief:CampaignBrief,status:'draft'|'generating'|'partial'|'ready'|'failed',assetIds:string[],createdAt,updatedAt,isDemo:boolean}. CampaignBrief {message,headline,sellingPoints:string[],concept,schedule:string[],requirements:string[]}.
CreativeAsset: {id,name,kind:'design'|'image'|'video'|'copy'|'website'|'print'|'presentation',agentId:null|string,propertyId:null|string,campaignId:null|string,brandKitId:null|string,status:'draft'|'ready'|'failed'|'stale',url:null|string,thumbnailUrl:null|string,content:string,metadata:Record<string,unknown>,favorite:boolean,sourceAssetId:null|string,version:number,createdAt,updatedAt,isDemo:boolean}. metadata holds editable layers/template/channel/disclosure; no arbitrary executable model code.
CalendarEvent: {id,title,date:'YYYY-MM-DD',channel,status:'draft'|'review'|'approved'|'planned'|'published_manual',caption,assetId:null|string,propertyId:null|string,campaignId:null|string,isDemo:boolean}.
WorkspaceState: {mode:'live'|'demo',brandKits:BrandKit[],activeBrandKitId:string|null,properties:WorkspaceProperty[],campaigns:Campaign[],assets:CreativeAsset[],events:CalendarEvent[],agent: {id,name,brokerage,email,phone,city,state}|null}.

## HTTP contracts

All use existing lib/api request wrapper through workspace-api.ts.
GET /api/workspace/state?mode=live|demo -> WorkspaceState. Import current live agent + saved listings into response without overwriting local edits. Demo loads fictional seeds automatically, no gateway/research calls.
PUT /api/workspace/records/{collection}/{id}?mode=... body entity -> saved entity. collections brandKits, properties, campaigns, assets, events. PATCH same path merges fields; DELETE same path removes only selected entity. Validate collection and payload, parameterized SQL. Separate namespace mode in DB. Brand changes persist, asset branding resolved from brandKitId; explicit campaign rebrand action marks/updates affected content.
POST /api/workspace/demo/reset -> resets ONLY demo records, returns state.
POST /api/workspace/campaigns/generate?mode=... body {campaignId,renderVideo?:boolean,useAI?:boolean} -> {jobId}; campaign module uses store.new_job/background thread, existing /api/jobs/{id} polling. Demo deterministic template generation, never masquerades as live AI. Progressive assets persist individually; retry asset endpoint.
GET /api/workspace/campaigns/{id}/export?mode=... -> ZIP from locally rendered files, no fetch of arbitrary remote URLs.
POST /api/workspace/assistant?mode=... {message,propertyId?,campaignId?,useAI?:boolean} -> {message,actions:[{type,label,payload}],assets?:CreativeAsset[]}. Validate allowlist; no arbitrary code. Suggested expensive operations must be confirmed in UI.
Other feature routers use /api/workspace/brand..., /content..., /video..., /presentations... to avoid conflicts. Agent provides exact endpoint report to lead.

## Frontend conventions

All tool components default or named export with props `{state: WorkspaceState; refresh: () => Promise<void>}` and optionally `initialPropertyId?:string`. Use `useWorkspace()` context from web/components/workspace/WorkspaceProvider.tsx supplied by lead. Provider exports state, loading, error, refresh, mode, save(collection,record), remove(collection,id), activePropertyId,setActivePropertyId. Components can take no props and consume provider if easier; consistent standard is provider. Tool route mapping lead-owned.
Workspace API exports `getWorkspace(mode)`, `saveRecord(mode,collection,record)`, `patchRecord(mode,collection,id,patch)`, `deleteRecord(mode,collection,id)`, `workspaceRequest<T>(path,mode,options?)`; path relative to /api/workspace, mode appended automatically. `useWorkspace` wraps save/remove.
Use CSS prefix ws- for layout classes; design owns workspace.css. Tools can use inline styles and existing Tailwind utilities. Shared visual tokens: --ws-bg:#f5f4f0, --ws-surface:#fff, --ws-ink:#222521, --ws-muted:#6c726b, --ws-line:#e2e3dc, --ws-accent:#316650, --ws-soft:#e9efe9. Main font existing Geist/system sans; editorial Georgia sparingly. 16px mobile gutters. Avoid legacy dark token text on white surfaces. Native semantic buttons and focus states.

## Verification

No billed calls by agents. Use deterministic fixtures and unittest, local HTTP, tsc/eslint/build and available Chrome. Demo must have real working template exports and playable locally rendered video, not empty placeholders. Explicitly distinguish conceptual illustrative media from photography, and local scheduling from actual publishing. Report exact completed features, missing capabilities, tests and touched files. No claims of live provider verification without actually running authorized calls.

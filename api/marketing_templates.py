"""Self-contained marketing documents. All supplied text is escaped, never markup."""

import html
import re
from urllib.parse import urlsplit


def _esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


# Local font stacks keep downloads useful offline; no remote assets or scripts.
_STYLE = """
/* Open editorial canvas; navigation and an evidence sidebar frame the main story. */
:root{--bg:#f5f7fa;--paper:#fff;--ink:#182b3a;--muted:#526575;--line:#d6e0e7;--accent:#076c75;--soft:#e7f2f2;--display:Georgia,'Times New Roman',serif;--body:Arial,Helvetica,sans-serif;color-scheme:light}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#101c24;--paper:#172731;--ink:#ecf2f5;--muted:#b0c2cd;--line:#344b59;--accent:#80d9db;--soft:#203c44;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#101c24;--paper:#172731;--ink:#ecf2f5;--muted:#b0c2cd;--line:#344b59;--accent:#80d9db;--soft:#203c44;color-scheme:dark}
*{box-sizing:border-box}html{scroll-padding-top:24px}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 var(--body)}a{color:var(--accent);text-underline-offset:4px;overflow-wrap:anywhere}a:hover{text-decoration-thickness:2px}a:focus-visible,summary:focus-visible{outline:3px solid var(--accent);outline-offset:5px}p,h1,h2,h3{margin:0}p{max-width:68ch;color:var(--muted)}h1,h2,h3{text-wrap:balance}h1{font:400 clamp(36px,5.5vw,64px)/1.1 var(--display);letter-spacing:-.035em;max-width:19ch}h2{font:400 clamp(26px,3vw,36px)/1.2 var(--display);letter-spacing:-.02em}h3{font:600 18px/1.4 var(--body)}.wrap{max-width:1160px;margin:auto;padding-left:max(20px,env(safe-area-inset-left,0px));padding-right:max(20px,env(safe-area-inset-right,0px))}.draft{background:var(--soft);color:var(--muted);font-size:12px;padding-block:10px}.draft .wrap{max-width:1160px}header{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:16px;padding-block:24px;border-bottom:1px solid var(--line)}.brand{color:var(--ink);font-weight:700;text-decoration:none}.brand small{display:block;font-weight:400;color:var(--muted);font-size:12px}nav{display:flex;flex-wrap:wrap;gap:20px;font-size:13px}nav a{text-decoration:none;color:var(--muted)}.eyebrow{font-size:11px;letter-spacing:.15em;text-transform:uppercase;font-weight:700;color:var(--accent)}.hero{padding-block:64px;display:grid;grid-template-columns:minmax(0,1fr) 300px;align-items:center;gap:60px}.hero-copy{display:grid;gap:24px}.intro{font-size:18px}.identity{background:var(--paper);border:1px solid var(--line);padding:32px;display:grid;gap:20px}.monogram{color:var(--accent);font:400 60px/1 var(--display);letter-spacing:-.06em}.identity strong{font-size:20px}.identity p{font-size:14px}.identity hr{width:100%;border:0;border-top:1px solid var(--line);margin:0}.actions{display:flex;align-items:center;flex-wrap:wrap;gap:18px}.button{display:inline-flex;align-items:center;justify-content:center;min-height:46px;padding:10px 20px;border:1px solid var(--accent);background:var(--accent);color:var(--paper);text-decoration:none;font-size:14px;font-weight:700}.button:hover{text-decoration:underline}.secondary{background:transparent;color:var(--accent)}section{padding-block:40px;border-top:1px solid var(--line)}.section-head{display:grid;grid-template-columns:230px minmax(0,1fr);gap:44px}.section-head>div{display:grid;align-content:start;gap:18px}.section-label{display:grid;align-content:start;gap:10px}.services{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:26px}.service{display:grid;align-content:start;gap:12px;padding-block:8px}.service p{font-size:15px}.sales{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 28px}.sale{padding-block:20px;border-bottom:1px solid var(--line);display:grid;gap:5px}.sale-top{display:flex;justify-content:space-between;align-items:baseline;gap:14px;flex-wrap:wrap}.sale-price{font-size:20px;letter-spacing:-.03em;font-variant-numeric:tabular-nums}.sale h3{font-size:15px}.sale p,.fine{font-size:12px}.pill{display:inline-block;border:1px solid var(--line);padding:3px 8px;color:var(--muted);font-size:11px}.contact{background:var(--paper);padding:32px;display:grid;gap:20px}.social{display:flex;flex-wrap:wrap;gap:16px;font-size:13px}footer{border-top:1px solid var(--line);padding-block:28px;color:var(--muted);font-size:12px}.skip{position:absolute;left:16px;top:-100px;background:var(--paper);padding:12px;z-index:3}.skip:focus{top:12px}li{color:var(--muted);padding-left:4px}ul{margin:0;padding-left:20px;display:grid;gap:10px}.plan-hero{padding-block:48px;display:grid;gap:22px}.plan-hero h1{max-width:22ch}.plan-layout{display:grid;grid-template-columns:210px minmax(0,1fr);gap:44px;padding-bottom:48px}.contents{align-self:start;position:sticky;top:24px;display:grid;gap:14px;font-size:13px}.contents a{text-decoration:none}.contents p{font-size:12px}.plan-body{min-width:0}.plan-body section:first-child{padding-top:0;border-top:0}.plan-body section{display:grid;gap:24px}.lead{background:var(--soft);padding:24px;display:grid;gap:12px}.context{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:24px}.context article{display:grid;align-content:start;gap:8px}.context h3{font-size:14px}.context p{font-size:14px}.priority{background:var(--paper);border:1px solid var(--line);padding:24px;display:grid;gap:18px}.priority-head{display:flex;align-items:baseline;flex-wrap:wrap;gap:12px}.step{font-size:12px;color:var(--accent);font-weight:700}.priority dl{margin:0;display:grid;gap:14px}.priority dt{font-size:11px;text-transform:uppercase;letter-spacing:.09em;font-weight:700;color:var(--accent)}.priority dd{margin:4px 0 0;color:var(--muted);font-size:15px}.weeks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:28px}.week{display:grid;align-content:start;gap:12px;border-top:2px solid var(--accent);padding-top:16px}.week h3{font-size:17px}.week li{font-size:14px}.brief{display:grid;gap:12px;padding-block:22px;border-bottom:1px solid var(--line)}.brief h3{font-size:16px}.brief p{font-size:15px}.review{display:grid;gap:14px;background:var(--soft);padding:24px}.checklist{list-style-type:square}.sources summary{cursor:pointer;color:var(--accent);font-size:14px}.sources ul{margin-top:16px}.sources li{font-size:13px}main,article,aside,section,.hero>*,.section-head>*,.context>*{min-width:0;overflow-wrap:anywhere}
@media(max-width:800px){.hero{grid-template-columns:minmax(0,1fr) 240px;gap:28px}.section-head{grid-template-columns:180px minmax(0,1fr);gap:24px}.plan-layout{grid-template-columns:1fr;gap:32px}.contents{position:static;display:flex;flex-wrap:wrap;gap:12px 20px}.contents .eyebrow,.contents p{flex-basis:100%}}
@media(max-width:600px){.wrap{padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}header{padding-block:18px}nav{gap:16px}.hero{grid-template-columns:1fr;padding-block:36px;gap:28px}.hero-copy{gap:20px}.identity{padding:24px;grid-template-columns:60px minmax(0,1fr);gap:16px}.identity hr,.identity .fine{grid-column:1/-1}.monogram{font-size:48px}.section-head{grid-template-columns:1fr;gap:24px}section{padding-block:32px}.sales,.weeks,.context{grid-template-columns:1fr}.contact,.priority,.lead,.review{padding:22px}.plan-hero{padding-block:32px}.intro{font-size:17px}}
@media print{:root{--bg:#fff;--paper:#fff;--ink:#182b3a;--muted:#465966;--line:#cbd5df;--accent:#07545b;--soft:#f0f5f5;color-scheme:light}body{font-size:11pt}nav,.contents,.skip{display:none}.wrap{max-width:none;padding:0}.hero{padding-block:24px}.plan-layout{display:block}.plan-hero{padding-block:24px}h1{font-size:32pt}h2{font-size:23pt}.priority,.week,.brief,.sale,.review{break-inside:avoid}section{padding-block:24px}.draft{background:none;border-bottom:1px solid var(--line)}a{color:inherit}.button{background:none;color:var(--ink);min-height:0}.plan-body section{break-before:auto}}
"""


def _page(title, content, description):
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{_esc(title)}</title><meta name="description" content="{_esc(description)}">
<style>{_STYLE}</style></head><body>{content}</body></html>'''


def _url(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("https", "http") and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    return None


def _money(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
        return f"${value:,.0f}"
    return None


def render_website(identity: dict, presence: dict, copy: dict, portfolio: dict | None = None) -> str:
    """Render old and new saved copy with optional, explicitly sampled closed sales."""
    name = identity.get("name") or identity.get("fullName") or "Real estate professional"
    brokerage = identity.get("brokerage") or ""
    market = ", ".join(str(identity[k]) for k in ("city", "state") if identity.get(k))
    initials = "".join(part[0] for part in str(name).split()[:2]).upper()
    contacts = []
    email, phone = identity.get("email"), identity.get("phone")
    if isinstance(email, str) and re.fullmatch(r'[^\s<>"@]+@[^\s<>"@]+\.[^\s<>"@]+', email):
        contacts.append(f'<a class="button" href="mailto:{_esc(email)}">{_esc(email)}</a>')
    if isinstance(phone, str):
        normalized = re.sub(r"[^+\d]", "", phone)
        if re.fullmatch(r"\+?\d{7,15}", normalized):
            contacts.append(f'<a href="tel:{_esc(normalized)}">{_esc(phone)}</a>')
    links = []
    for label, key in (("Website", "website"), ("LinkedIn", "linkedinUrl"), ("Facebook", "facebookUrl")):
        url = _url(presence.get(key))
        if url:
            links.append(f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer">{label} ↗</a>')
    services = "".join(f'<article class="service"><h3>{_esc(s.get("title"))}</h3><p>{_esc(s.get("description"))}</p></article>'
                       for s in copy.get("services", []))
    sales = []
    portfolio = portfolio or {}
    # An unmatched portfolio must not be presented as this agent's sales history.
    if portfolio.get("matchedKey"):
        for sale in portfolio.get("recentClosings", [])[:6]:
            address = sale.get("address") or "Address not provided"
            location = ", ".join(str(sale[k]) for k in ("city", "state") if sale.get(k))
            date = str(sale.get("soldDate") or "")[:10]
            side = {"seller": "Seller representation", "buyer": "Buyer representation"}.get(sale.get("side"), "Closed transaction")
            price = _money(sale.get("soldPrice")) or "Price not available"
            details = []
            for key, label in (("beds", "beds"), ("baths", "baths"), ("sqft", "sq ft")):
                if sale.get(key) is not None:
                    details.append(f'{_esc(sale[key])} {label}')
            sales.append(f'<article class="sale"><div class="sale-top"><span class="sale-price">{_esc(price)}</span><span class="pill">{_esc(side)}</span></div><h3>{_esc(address)}</h3><p>{_esc(location)}</p><p>{" · ".join(details)}</p><p>Closed{(" · " + _esc(date)) if date else " · date not provided"}</p></article>')
    evidence = ""
    if sales:
        evidence = f'''<section id="sales" class="section-head"><div class="section-label"><div class="eyebrow">Recorded experience</div><h2>Selected closed sales</h2></div><div><div class="sales">{''.join(sales)}</div><p class="fine">A selection from the saved MLS results, not a complete career history. Seller and buyer roles are labelled separately. These homes are sold, not currently available. Prices are historical transactions, not valuations or current market guidance. Co-listed and co-sold transactions are not included.</p></div></section>'''
    contact_markup = "".join(contacts) or '<p>Contact details must be confirmed before publishing.</p>'
    content = f'''<a class="skip" href="#main">Skip to content</a>
<div class="draft"><div class="wrap">Portfolio draft · Review facts, photo rights and required brokerage disclosures before publishing.</div></div>
<div class="wrap"><header><a class="brand" href="#main">{_esc(name)}<small>{_esc(brokerage)}</small></a><nav aria-label="Page sections"><a href="#about">About</a><a href="#services">Services</a>{'<a href="#sales">Closed sales</a>' if sales else ''}<a href="#contact">Contact</a></nav></header>
<main id="main"><div class="hero"><div class="hero-copy"><div class="eyebrow">{_esc(market or 'Real estate representation')}</div><h1>{_esc(copy.get('headline'))}</h1><p class="intro">{_esc(copy.get('intro'))}</p><div class="actions"><a class="button" href="#contact">Discuss your next move ↗</a>{'<a href="#sales">Explore closed sales</a>' if sales else '<a href="#services">Explore services</a>'}</div></div><aside class="identity" aria-label="Your agent"><div class="monogram" aria-hidden="true">{_esc(initials)}</div><div><strong>{_esc(name)}</strong><p>{_esc(brokerage)}</p><p>{_esc(market)}</p></div><hr><p class="fine">Considering a move? Get in touch to discuss your property, your goals and the next steps.</p></aside></div>
<section id="about" class="section-head"><div class="section-label"><div class="eyebrow">Meet your agent</div><h2>A local point of contact.</h2></div><div><p class="intro">{_esc(copy.get('about'))}</p></div></section>
<section id="services" class="section-head"><div class="section-label"><div class="eyebrow">Working together</div><h2>How I can help</h2></div><div class="services">{services}</div></section>{evidence}
<section id="contact"><div class="contact"><div class="eyebrow">Start a conversation</div><h2>What does your next move look like?</h2><p>Share your goals and timeline{' in ' + _esc(market) if market else ''}. Contact {_esc(str(name).split()[0])} directly to discuss the next step.</p><div class="actions">{contact_markup}</div>{'<div class="social" aria-label="Online profiles">' + ''.join(links) + '</div>' if links else ''}</div></section></main>
<footer>{_esc(name)}{' · ' + _esc(brokerage) if brokerage else ''}<br>Portfolio draft. Confirm current affiliation, required licensing details and brokerage approval before publishing.</footer></div>'''
    return _page(f"{name} | Portfolio", content, f"Real estate portfolio for {name}. Services, selected closed sales and direct contact details.")


def render_strategy(name: str, strategy: dict, sources: list | None = None) -> str:
    """Readable execution brief; compatible with existing saved strategy objects."""
    overview = "".join(f'<article><h3>{_esc(label)}</h3><p>{_esc(strategy.get(key))}</p></article>'
                       for label, key in (("Evidence to check", "primaryGap"), ("Opening opportunity", "openingAngle"),
                                          ("Possible constraint", "likelyObstacle"), ("Practical response", "response"))
                       if strategy.get(key))
    priorities = "".join(f'''<article class="priority"><div class="priority-head"><span class="step">Priority {i + 1}</span><h3>{_esc(p.get('title'))}</h3></div><dl><div><dt>Saved observation · verify currency</dt><dd>{_esc(p.get('observation'))}</dd></div><div><dt>Next action</dt><dd>{_esc(p.get('action'))}</dd></div><div><dt>Measure and review</dt><dd>{_esc(p.get('measure'))}</dd></div></dl></article>'''
                         for i, p in enumerate(strategy.get("priorities", [])))
    weeks = "".join(f'<article class="week"><div class="eyebrow">{_esc(w.get("week"))}</div><h3>{_esc(w.get("focus"))}</h3><ul>'
                    + "".join(f'<li>{_esc(task)}</li>' for task in w.get("tasks", [])) + '</ul></article>'
                    for w in strategy.get("weeklyPlan", []))
    ideas = "".join(f'<article class="brief"><div class="eyebrow">{_esc(item.get("channel"))}</div><h3>{_esc(item.get("format"))}</h3><p>{_esc(item.get("idea"))}</p></article>'
                    for item in strategy.get("contentIdeas", []))
    points = "".join(f'<li>{_esc(point)}</li>' for point in strategy.get("talkingPoints", []))
    source_links = []
    for source in sources or []:
        if not isinstance(source, dict):
            continue
        url = _url(source.get("url"))
        if url:
            source_links.append(f'<li><a href="{_esc(url)}" target="_blank" rel="noopener noreferrer">{_esc(source.get("title") or url)}</a></li>')
    sources_html = ('<details class="sources"><summary>Public-summary source links</summary><p class="fine">These are the saved research sources, not proof of every recommendation or current account ownership.</p><ul>' + ''.join(source_links) + '</ul></details>') if source_links else ''
    content = f'''<a class="skip" href="#main">Skip to plan</a><div class="draft"><div class="wrap">Working strategy · Based on saved data. Confirm account access and current information before acting.</div></div>
<div class="wrap"><header><div class="brand">{_esc(name)}<small>Marketing execution brief</small></div><span class="pill">30-day plan · Recommendations, not forecasts</span></header>
<div class="plan-hero"><div class="eyebrow">Build on the work you already do</div><h1>A clearer presence.<br>A practical next month.</h1><p class="intro">{_esc(strategy.get('summary'))}</p></div>
<div class="plan-layout"><nav class="contents" aria-label="Strategy sections"><div class="eyebrow">In this plan</div><a href="#opportunity">Opportunity & evidence</a><a href="#priorities">Priority actions</a><a href="#schedule">Weekly execution</a><a href="#content">Content briefs</a><a href="#review">Review & safeguards</a><p>Start with verification. Then ship a small, measurable pilot.</p></nav>
<main id="main" class="plan-body"><section id="opportunity"><h2>Where to focus</h2><div class="lead"><div class="eyebrow">Recommended first move</div><p>{_esc(strategy.get('recommendedFocus'))}</p></div><div class="context">{overview}</div>{'<details class="sources"><summary>Why this focus</summary><ul>' + points + '</ul></details>' if points else ''}</section>
<section id="priorities"><div class="section-label"><div class="eyebrow">Work in dependency order</div><h2>Three priorities, not every channel.</h2></div>{priorities}</section>
<section id="schedule"><div class="section-label"><div class="eyebrow">Your next 30 days</div><h2>Turn the plan into deliverables.</h2></div><div class="weeks">{weeks}</div></section>
<section id="content"><div class="section-label"><div class="eyebrow">A small content pilot</div><h2>Make each piece useful.</h2><p>Use these briefs only after confirming channel access and the rights to any transaction details or images.</p></div>{ideas}</section>
<section id="review"><h2>Measure, learn, then decide.</h2><div class="review"><h3>A simple weekly review</h3><ul><li>Before making changes, record the date, confirmed profile links, contact accuracy, and any available native analytics. Leave unavailable metrics marked “not available”.</li><li>Keep a small log: date, channel, content link, call to action, profile visits or link clicks when available, and enquiries attributed by the person contacting you. Do not treat followers as leads.</li><li>Review once a week. At day 30, compare the same metrics with your baseline. A small sample is a learning signal, not proof that a channel caused a sale.</li><li>Keep the work you can sustain. Adjust one variable for the next month rather than adding several channels or assuming a paid budget.</li></ul></div><h3>Before anything goes live</h3><ul class="checklist"><li>Confirm account ownership, contact details, current affiliation, required licensing disclosures and brokerage approval.</li><li>Blocked, unconfirmed or unreadable pages are unknowns. They do not establish an absent website, weak performance or an inactive account.</li><li>Agent transaction medians describe a historical sample, not the whole market or a current property valuation.</li><li>Use only approved photos and transaction details; obtain permissions and remove client identifiers. Never assume future closings are scheduled.</li><li>Use inclusive, fair-housing-compliant messaging. Review requests should be voluntary, neutral and non-incentivized, without selecting only satisfied clients.</li></ul>{sources_html}</section></main></div><footer>Prepared for {_esc(name)} from the saved agent profile and public research. Verify observations before using this working plan. Suggested activity levels are not performance or revenue guarantees.</footer></div>'''
    return _page(f"{name} | Marketing plan", content, "An evidence-led marketing plan with priority actions, a four-week schedule, content briefs and review safeguards.")

# Plug Employ Intelligence: notes for Claude

Full plan and decisions: docs/PLAN.md. How to run: README.md.

## Working with Savannah
- Founder, no programming experience. Explain in plain, brief language.
- Ask permission before installing anything or running commands. Group steps into one approval.
- Never ask for API keys in chat. Keys go only in `.env` (never committed).
- Keep replies short. Don't re-explain things already in README/PLAN.

## Rules
- Mac: 2020 Intel MacBook Air, 8 GB memory, macOS Sonoma. No Docker.
- Stack: Python 3.12 (python.org), FastAPI, Jinja + HTMX + Tailwind, PostgreSQL 17 (Postgres.app),
  SQLAlchemy + Alembic, APScheduler. Add-ons live in `.venv`, listed in requirements.txt.
- Every table with customer data has `account_id`.
- Official APIs only. Respect robots.txt. No scraping workarounds.
- API budget: $50/month during the prototype.
- Test ZIPs: 37934, 37922, 37932, 37923, 37919, 37909.
- Lead tracker: status, notes, follow-up dates. No calling features. Close CRM is optional.

## Commands
- Live app: https://app.plugemploy.com since 2026-10-25 (GoDaddy CNAME app -> plug-employ-leads.onrender.com; APP_BASE_URL set in Render; Google OAuth redirect URIs for both). Render (Blueprint in render.yaml, deploys on push to main).
  Render web service is 2 GB / 1 CPU (Standard) by 2026-10-28, OVERTURE_PARALLEL=2 in Render (set in Render's dashboard, not render.yaml): one
  Overture/DuckDB search peaks near 500 MB; overture.fetch_places runs OVERTURE_PARALLEL Overture reads at once (default 1; 2-3 needs 2 GB);
  a ZIP read is cached 12h and cached ZIPs skip the line. nightly.run_for_account locks per account only.
  GitHub: plugemploy/plug-employ-intelligence (private). The Mac copy is for testing changes only; nightly search is off there.
- Start app on the Mac (testing): `./start.sh`, then open http://127.0.0.1:8000
- psql: /Applications/Postgres.app/Contents/Versions/latest/bin/psql -h localhost plug_employ_dev
- Install add-ons: `.venv/bin/pip install -r requirements.txt`

## Status
- Phase 0 done (2026-10-21): hello-world page with database check.
- Phase 1 done (2026-10-21): accounts (dropdown, no logins yet) and lead tracker. Alembic for DB changes. Sample data: `scripts/seed.py`. Tests: `.venv/bin/python -m pytest`.
- Phase 2 done (2026-10-21): Google Places (New) Text Search on /search, filters, dedupe, budget guard (api_usage table, $0.035/request at full price). Real leads go in account "Plug Employ (real leads)".
- Phase 3 built (2026-10-21): Claude Haiku 5.5 scores leads 1-10 (app/scoring.py), Score button on leads list, auto-score after search. Not yet run for real.
- Nightly search built (2026-10-21): app/nightly.py, APScheduler checks every 15 min and catches up if the Mac slept. /nightly page. Real account on at 2am, 20 searches.
- Usage page + per-account limits + website check built (2026-10-21). See PLAN.md Business model.
- My business page (description, ZIPs, industries per account) built (2026-10-21). Gmail connect (gmail.readonly, token encrypted with APP_SECRET_KEY) replaces the contacts upload: Emailed tag + follow-up after 14 quiet days. Setup: docs/GMAIL_SETUP.md. Connect only via http://127.0.0.1:8000. Full re-score of real leads is saved for the final test run.
- Learning from results built (2026-10-21): Won/Not interested + reason feed past_results into scoring; What's working panel.
- #3 built (2026-10-21): Gmail drafts (app/outreach.py, never sends to leads), Monday 8am digest to self (app/digest.py), renewal follow-up 30 days before contract_end. Needs gmail.compose scope + reconnect.
- Close CRM built (2026-10-21): app/close_crm.py sends leads as Potential (dedupe by domain/name), syncs VA statuses back nightly (STATUS_MAP), optional nightly auto-send (since 2026-11-04: every unsent lead with a phone, any score). CLOSE_API_KEY is one org for now; per-account later.
- Multi-company + Google sign-in built (2026-10-21): organizations > accounts > users (owner/admin/publisher), app/auth.py (encrypted session cookie), /signup, /admin team page. First sign-in on an empty users table claims the "Plug Employ" org. Close limited to that org (close_crm.OWNER_ORG).
- Setup wizard + industry picker built (2026-10-21): /setup (description, ZIPs, ~145 grouped business types in app/catalog.py with search, select all, custom; Claude suggests from description), /setup/first starter search (10 searches). New accounts redirect to /setup until done.
- Plans built (2026-10-21): app/plans.py Personal $99 ($15 allowance), Wholesale $60/publisher ($10), Owner (only .env cap). organizations.plan_tier. Searches-left meter, nightly pacing (nightly_quota), Find leads skips searches done in last 30 days.
- Stripe built (2026-10-21): app/billing.py, /billing (Checkout, return, Stripe portal), daily status sync; plans beta ($49, $8, 30-day trial), founding ($79), personal, wholesale (per publisher). Prices auto-created by lookup key pei_<tier>_monthly. Cancelled = searches paused.
- Owner/manager names (2026-10-21): website check also reads a linked About/Team page (robots.txt respected); scoring returns contact_name/contact_title only when the website states them; used in drafts, Close contact, digest.
- Delete/restore leads + duplicate check on Add lead + Gmail "we never sell your data" checkbox (2026-10-22).
- Beta prep Day 1 (2026-10-22): plans Standard $99 (no Gmail) / Pro $149 / Premium placeholder / free 30-day Beta for
  new sign-ups; per-plan nightly max; no shared overall cap; Send feedback box (owner reads /feedback); secure cookies on https.
- Premium $299 (2026-10-22): 20 ZIPs x 70 business types, shown as unlimited; limits enforced on save.
- Live on Render + background Find leads with progress bar + newest/date-added filters + owner-only costs (2026-10-22).
- Beta results (2026-10-22): statuses New > Contacted > Appointment set > Appointment shown > Sold (+ Not interested);
  each step's first date kept (contacted_at..sold_at). Sold leads: MRR, contract months (sets renewal), one-time Ad
  Management Fee. My results page (everyone); /beta + /beta.csv for the owner (companies with at least one user).
  Testers sign up at /signup and must be Google test users.
- Dashboard (2026-10-22): /dashboard donut of leads by status (app/dashboard.py, colors checked for color-blind
  readers); clicking a slice or row loads that status's leads below (/dashboard/breakdown).
- Sale pop-up + beta survey (2026-10-22): marking Sold pops up "Log this sale" (MRR, months, fee, found_elsewhere);
  Dashboard reminds about sales missing amounts. Beta orgs get a one-time survey pop-up from day 25 (would pay/plan,
  0-10 recommend, hours saved, quote + permission; "Ask me later" = 3 days); preview at /survey. All on /beta + CSV.
- Close per account (2026-10-22): each account pastes its own Close API key on My business (verified with Close
  /me, stored encrypted with APP_SECRET_KEY; close_crm.key_for). The .env CLOSE_API_KEY is only a fallback for the
  "Plug Employ" org. Close is on Beta/Pro/Premium (plans "close"), not Standard. Unknown Close statuses change nothing.
- Beta plan: Day 2 put it online (Render + domain), Day 3 test as a new customer and invite testers.
- Overture lead source (2026-10-22): Find leads + nightly search use Overture Maps' open places data (app/overture.py,
  DuckDB reads one ZIP's area from the public S3 release; storable/shareable under CDLA-Permissive/Apache/CC0), not
  Google Places (Google's terms only allow storing place IDs). ZIP areas from app/data/zip_centroids.csv (Census ZCTA
  2025). Business types -> Overture categories in app/overture_types.py. Skips closed, confidence < 0.5, no phone/website,
  duplicates (links older Google leads via overture_id); max 30 added per search, independents before brands.
  Plans count searches (plans "searches"), not dollars; allowance_usd now only caps Claude cost.
- Launch bundle (2026-10-23): Overture is the live lead source (Google Places no longer called; older Google leads
  keep their stored data pending attorney). Reasons to reach out (app/signals.py: nightly re-read of top 40 leads'
  sites + News/Events page, Claude lists timely items; LeadSignal; Dashboard card, lead box, 🔔 badge/filter).
  Like your customers card (dashboard.like_your_customers). Local pages to watch (app/local_pages.py: up to 5 URLs on
  My business, weekly, ribbon cuttings/new members -> signals or new leads). New in your territory
  (app/new_in_area.py: per-ZIP Overture id snapshots per release; first release is a baseline). Scoring: affluent
  homeowners, multi-location OK, founded_year from site, full 1-10 range; Re-score all my leads button.
- Client import (2026-10-25): /clients/import (My business link; owner can import for any account from /beta).
  CSV with flexible headings (app/client_import.py); rows marked Sold (existing lead matched via find_duplicate,
  else added) with MRR/months/fee/start date + renewal; Lead.source="import" is excluded from results metrics.
- One $49 plan (2026-10-28): billing.SELLABLE = ("pro",), label "Plug Employ", everything included, $6.50 Claude cap;
  Stripe price lookup key includes the price (pei_pro_49_monthly). Survey asks "Yes, at $49/month".
- Free search link (2026-10-28): /try signs up new companies on plan "free" (since 2026-10-29: up to 3 ZIPs x 2 business types, 6 searches ever,
  no Gmail/Close); existing users keep their plan. Since 2026-10-31 only /signup (offer=beta cookie) gives the Beta; any other new
  sign-in (Sign in page, /try) gets the free search, and Sign in's "New here?" links to /try. 15 seconds after its leads are ready (plans.first_leads_at) a $49 subscribe pop-up shows
  (main.subscribe_offer; "Maybe later" hides the pop-up a day). A purple Subscribe banner shows at once above every page (stays after Maybe later); banner load marks offer_seen_at. /signup still gives the 30-day Beta.
- Free search tracker + legal pages (2026-10-28): /beta shows /try sign-ups (signup_offer, offer_seen_at,
  checkout_started_at) apart from testers. /privacy and /terms are DRAFTS for the attorney; CONTACT_EMAIL env shows there.
- Live (2026-10-28): Stripe on the LIVE key (restricted rk_live_, "Full access except sensitive operations", account
  East TN Publication LLC); billing.sync unlinks subscriptions Stripe doesn't know. Google sign-in published (In production;
  Gmail scopes still unverified). CONTACT_EMAIL=admin@plugemploy.com. Email campaign link: /try.
- Nearby + setup counts (2026-10-28): one Overture read per ZIP (overture.fetch_area) keeps the ZIP plus reliable places
  within nearby_miles (2.5x ZIP radius, 3-10 mi, closest 25k). A search with < FILL_TO (15) good in-ZIP matches adds the
  closest nearby ones (Lead.nearby "Brighton, 6 mi from 48178", zip_code = their own ZIP; already-saved nearby ones don't
  count, so the next search reaches further). /setup/estimates shows "N · +M nearby" beside each type on /setup and
  My business (reads up to 5 ZIPs in the background via overture.warm). Tests block online reads (conftest).
- Time in app (2026-10-28): signed-in pages POST /ping on load and every 30s while visible and used in the last 2 min;
  users.active_seconds (gaps <= 60s), visits (new after 30 quiet min), last_seen_at. Shown on /beta (both tables) + CSV.
  Privacy draft mentions it.
- Offer teaser (2026-10-28): free search banner, pop-up and a blurred "locked leads" block under the list show
  "N more <type> leads near you and M other local businesses" (GET /offer/teaser, overture.waiting; polls while the
  area is read). Pop-up payback line ($300/mo x 12 vs price). No money-back guarantee (removed 2026-10-31);
  terms draft says payments aren't refunded.
- Pick leads for Close (2026-10-28): leads list has a 📞 checkbox column when Close is on; "select the top 20/50/100"
  ticks the highest scores, header box selects all, untick to skip, POST /close/send-selected (close_crm.sendable: not in Close, open, has phone).
- Terms agreement (2026-10-28): /signup and /try need a ticked box (Terms + Privacy; templates/_agree_box.html;
  the "not affiliated with or endorsed by N2" line moved into the terms 2026-10-31, LLC name not shown) before Google sign-in. users.terms_agreed_at +
  terms_version (auth.TERMS_VERSION). Earlier users are NOT asked (Savannah removed the one-time /agree page so it
  doesn't put testers off). Shown on /beta + CSV.
- VA offer (2026-10-28): free search users see a soft line under their leads ("N leads ready. Short on time to call
  them? We can hire and train someone...") with "I'm interested" (POST /va/interest -> organizations.va_interest_at);
  shown on /beta (Wants a VA column + funnel). Savannah follows up by email by hand.
- Free search top 20 (2026-10-29): plans.locked_ids = a free company's leads past its top FREE_SHOWN (20) by score
  (deleted ones keep their place). Locked leads never reach the browser: filtered from /leads, dashboard reasons/breakdown,
  CSV; get_lead raises LeadLocked -> /leads?msg. Locked rows show score, type, town, 🔔; header counts 8+ and reasons;
  Gmail line. search_jobs.reasons_after_free_search checks up to 150 leads' sites in the background after a free
  search (starter or Find leads). Subscribing (plan_tier pro) unlocks all.
- Faster searches (2026-10-29): website.check_unchecked reads 8 sites at once (PARALLEL; only URLs go to threads) and
  scoring.score_unscored asks Claude 6 at a time (_ask_in_parallel, plain snapshots of leads, budget checked per request);
  each lead is saved as it finishes. A Free search's /setup/first starts a background SearchJob and goes straight to
  /leads?search=, which refreshes itself every 4s while it runs (#leads-live, "Finding your leads…" card). Since 2026-10-31
  every plan's first search does this (main.starter_pairs: all ZIPs x as many types as fit in 10); the pop-up and /setup/progress are gone.
- Reasons first (2026-10-29): signals.check_account checks 6 sites at once (_look in threads, _save in the session;
  signals.checking[account] = [checked, total] while it runs). After a free search the leads page stays live with a
  "Looking for reasons to reach out…" card until it's done. Leads list (every account, every sort) puts leads with an
  active reason first, red "🔔 Reason to reach out" pill + the first reason's text, row tinted.
- One pass per lead (2026-10-29): app/pipeline.py reads each new lead's site once (website.read_site: homepage +
  About + News pages), scores it right away and, for a Free search, asks for reasons from the same visit; 8 at once,
  saved as each finishes. Used by search_jobs.run (Find leads, free search); nightly/rescore still use
  website.check_unchecked + scoring.score_unscored. A Free search starts when setup is saved ("Find my leads →"),
  no Run click. Tests: conftest blocks website.read_site.
- Any B2B (2026-10-30): sign-up, /try, sign-in and setup wording is for any B2B seller, not magazines. Scoring
  (build_system) tells Claude existing Sold customers are the best guide when there are some (clearly like several
  -> 8+, unlike any -> rarely above 7); Sold examples include "about: <score_reason>".
- Search caps (2026-10-30): one Find leads search covers up to main.SEARCH_MAX_ZIPS (5) ZIPs x SEARCH_MAX_TYPES (6)
  types (checked in POST /search; boxes grey out on the page). Territory on My business and the nightly search are unchanged.
- Give 30-day Beta (2026-10-30): owner button on /beta free search rows (POST /beta/give-beta) moves a free company
  to plan_tier beta, trial starting now (organizations.trial_started_at; plans.trial_start used by trial_ends and the
  survey). Leads stay and unlock. Testers table now hides only plan_tier "free" companies.
- Many searches at once (2026-10-31): app/limits.py caps website reads (16) and Claude requests (12) across the whole
  app (decorators on website.fetch_site/fetch_news/read_site, local_pages.fetch_page, scoring/signals.ask_claude); no
  waiting list. DB pool 10 + 30 overflow (app/db.py). Overture reads stay at OVERTURE_PARALLEL.
- Territory types cap (2026-10-31): every plan's max_industries = plans.MAX_TYPES (6; free 2, owner none) on setup and
  My business. Accounts saved earlier with more keep them until they next save My business.
- Send all to Close (2026-11-04): "📞 Send all N to Close" on the leads list (POST /close/send-all, close_crm.unsent_query).
  Sends over close_crm.BACKGROUND_OVER (25) run in a thread (close_crm.sending/finished; green progress card in #leads-live).
  send_leads saves each lead as it goes and matches existing Close leads by website domain or name, so re-sending never dupes.
- New types (2026-11-04, tester request): Generator company (names only; few in Overture), Landscape lighting (names
  only), Irrigation (irrigation_service + names) in Home Services.
- Nearby off by default (2026-11-06): thin-ZIP top-up only when accounts.include_nearby (My business checkbox "Also
  include businesses just outside my ZIP codes") or plan free (overture.includes_nearby). /setup/estimates hides +nearby
  counts when off. Leads already tagged Nearby stay.
- Accessibility (2026-11-06): aiming for WCAG 2.1 AA. Skip link, focus rings, named fields, pop-ups are dialogs
  (focus, Tab kept inside, Escape clicks the [data-dismiss] button), live regions for progress, slate-400 text darkened,
  links in sentences underlined, reduced motion. /accessibility statement page (footer link). axe-core showed 0 problems
  on every page (light + night mode). tests/test_accessibility.py checks every form field has a name.
- Beta lead cap (2026-11-07): plans "beta" max_leads 1000. plans.leads_found counts the account's leads ever (deleted
  count, imported clients don't); at the cap usage() sets searches_left 0 (Find leads + nightly stop, check_search
  message) and the meter shows a $49 Subscribe box. A search that reaches the cap adds only what fits.
- Fairer scoring (2026-11-09): Claude now sees the account's chosen business types (Target business types) and never
  marks a lead down for its type; any target ZIP counts fully; locally owned franchise offices (realtors, home
  services) count like independents; few reviews / no site text aren't reasons for low scores. A real local
  target-type lead starts at 7; 8+ needs a growth sign. Existing leads keep old scores until re-scored.
- May be closed (2026-11-02 branch, merged with removal 2026-11-11 after Teri Preas found ~300 of 900 leads closed in
  75032/75087/75189): app/closed.py. Listed website gone (website.dead_status: DNS gone, 404/410, "domain for sale";
  seen twice >= 5 min apart) -> removed. Didn't load (website.down_status: timeout, refused, 5xx; not SSL/401/403)
  -> flagged, looked at again >= 20h later (down_since), removed if still down, cleared if back. No website + Overture
  confidence < 0.5 -> removed, and searches skip such places (overture._consider/_reliable). Site says it closed
  (scoring closed_sign) -> flagged only. "Removed" = deleted_at + closed_reason, only if closed.removable (status New,
  not in Close, not import, never Still open); else flagged. Flagged: grey tag (_maybe_closed.html), sorted last, not
  in free top 20, never sent to Close (close_crm.sendable/unsent_query/top_unsent). Deleted leads shows the reason;
  Restore or Still open = never flagged again. Checks: after each search (double_check_soon), nightly run, and
  closed.check_daily for accounts without a nightly run (in-memory, ~daily). Counts on /beta + CSV.
- Other phone (2026-11-11, Teri found a wrong number): app/phones.py. When a site is first read (website.check_unchecked,
  pipeline), a local number on it that isn't the lead's is saved as Lead.other_phone (tel: links first, via
  html_to_text's "[phone: ...]" mark; fax and 800-type skipped). Main phone stays the map's (sites are often a
  salon-suite building, franchise HQ or out-of-state loan officer); a lead with no phone gets the site's
  (phone_source "website"). Both go to Close, CSV, search, dedupe; lead page shows both. Migration filled existing leads
  from saved website_text.
- Hijacked websites (2026-11-11, Teri: an OB doctor and Timbercreek Animal Hospital went to Close with gambling sites):
  website.looks_hijacked (2+ SPAM_WORDS, e.g. Indonesian slot spam) -> status "dead_hijacked", or scoring
  site_not_theirs (Claude: the site isn't the business's own) -> closed.drop_website: the lead stays, its website link
  moves to bad_website (+ bad_website_why, shown as text on the lead page), so it never reaches Close; not removed by
  the no-website rule; no contact/founded year from such pages. Migration did the same for existing leads (by
  website_text or a score_reason mentioning gambling). Leads already in Close keep the link there.
- No lead limit (2026-11-11, for Teri Preas, promised as many leads as she can find): plans "comp" = the Beta without
  max_leads (label "Beta (no lead limit)"); same 30 days from her Beta start, then searches pause. Owner button on
  /beta Beta rows "Lift lead limit" (POST /beta/give-comp) / "Put lead limit back" (POST /beta/end-comp). Gets the survey.
- Foursquare check (2026-11-11): app/foursquare.py reads FSQ OS Places live (Places Portal Iceberg catalog, DuckDB iceberg
  ext, FOURSQUARE_TOKEN in .env/Render; JWT expires monthly, renew on places.foursquare.com > OS Places > Access Data).
  One ZIP = 1-7 s, ~400 MB, one read at a time (_lock), cached 12h; warmed at /setup/estimates with Overture. Searches
  skip Overture places Foursquare marks closed and add its different phone as Other phone (other_phone_source).
  closed.check_account runs foursquare.check_account monthly per lead (fsq_checked_at): closed -> removed/flagged.
  Unreadable/expired token -> Overture only; /beta shows token_status 5 days before expiry. Test on Teri's ZIPs:
  ~4% of matched places closed, ~8% different phone, Foursquare has ~55% of Overture's. scripts/fsq_test.py re-runs it.
  Credit line in /privacy (Apache 2.0).
  2026-11-12: Render's FOURSQUARE_TOKEN differed from .env (S3 403 "No credentials are provided": catalog accepted it but
  vended no file credentials). Fixed by re-pasting the .env token in Render. /beta "Test Foursquare now" (foursquare.test_read)
  shows the full error. On renewal, update BOTH .env and Render.
- Gmail reconnect (2026-11-11, Render log showed RefreshError invalid_grant): gmail.gmail_service catches RefreshError,
  disconnects, keeps the address in accounts.gmail_lost and raises GmailExpired; leads page + My business show an amber
  "Gmail stopped working ... Connect Gmail again" notice until reconnected. Nightly logs it as one warning line.
- Find leads holds the territory (2026-11-12): ZIP codes, business types (picker + counts) and the nearby box moved from
  My business to /search, saved on every click (nightly uses them). "Find leads →" (POST /search) saves, then searches
  main.pick_search: up to 5 ZIPs x 6 types that still have pairs not searched in 31 days, in listed order, so repeat
  clicks work through a longer list; all recent -> message. "Save without searching" (action=save). My business keeps
  description, local pages, Gmail, Close, import, re-score.
- Leads lock after the free month (2026-11-15): when trial_over (unpaid, 30 days up; every Beta/comp company incl. Teri),
  plans.locked_ids = every lead but Sold + imported, using the free search lock (lead page, list, CSV, dashboard, /due,
  deleted); lock card with counts; has_email/has_close off (no Close sends, drafts, digest, Gmail tags). Countdown banner
  LOCK_WARN_DAYS (5) before (plans.locks_soon). /beta: "Leads lock this week" list, lock date under Plan, "Second free
  month?" flag (same Close key or ZIP as an ended company, main.repeat_signups). Terms draft "Free month" section,
  TERMS_VERSION 2026-11-15. trial_ends is computed in UTC (DST had added an hour).
- Send to Close from /beta (2026-12-07): owner button "📞 Send all N to Close" under a Close-connected account
  (POST /beta/close-send) sends its sendable leads to that account's OWN Close key in the background (needs a plan
  with Close); /beta shows progress and the last result. A 401 from Close usually means their Close trial/plan ended.
- Confirmed contacts (2026-12-17, Dylan Land's setter: a third of 56 leads had a bad phone or email). app/contacts.py: the
  email on the business's own website (own domain or free mailbox only; Contact page read when no email is listed) beats
  the listing's; emails whose domain can't take mail come off (Cloudflare DNS lookup of the domain only; bad_emails).
  app/phones.py: Lead.phone_confirmed "website"/"foursquare" = two independent sources list the number; Foursquare never
  confirms a listing it supplied (listing_source, ~12% in 37934; blank on leads from before this). ✓ tag, leads filter,
  "Send only the N confirmed" (leads page, /beta), nightly "Only send confirmed" (accounts.close_confirmed_only), CSV.
  Lead page "Wrong number" / "Bad email": off for good (bad_phones/bad_emails), counts on /beta + CSV incl. how many wrong
  ones had the tag. Older leads: migration uses saved text, then contacts.check_account re-reads 300 sites a day per
  account. Imported clients and Sold leads keep their email. Leads already in Close aren't updated there.
- Missed payments (2026-12-18, Randy Stager paid but searches stayed paused): billing.catch_missed lists finished
  Stripe Checkouts from the last 45 days and moves any company not yet linked to an active subscription to the plan
  it paid for (the customer closed the tab before /billing/return). Runs in sync_all (every 15 min) and when an
  unpaid company opens /billing ("We found your payment").
  A stopped search's plan-limit message ("You've found your 1,000 free leads") is hidden once the account can search
  again (plans.current_error: Find leads, top bar via search_jobs.for_bar, nightly line on Leads).
  pipeline.run reads/scores newest leads first (a search's own leads before an older unscored backlog) and the
  search bar shows "reading websites and scoring (N of M)".
- Memory (2026-12-25, Render ran out of 2 GB during the nightly run on Dec 21 and 24): overture keeps 10 ZIP reads,
  packed (_pack: 1-2 MB per ZIP instead of 16-35); nightly.free_memory drops the map data after the nightly run and hands memory
  back (malloc_trim). A Foursquare read waits for Overture reads and holds new ones back (overture.no_reads).
  website.get stops a page download at 2 MB (use it, not client.get, for business sites). Accounts whose free month
  ended skip searching, reading, scoring and reasons at night; checks on the leads they have still run.
- Next: attorney review of /privacy + /terms, Google verification (Gmail), territory lock, Google verification, per-account Close status mapping.

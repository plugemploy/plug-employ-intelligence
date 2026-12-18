"""Subscription plans and their monthly usage allowance.

The allowance is an estimate of API cost (Google searches, Claude scoring and drafts) included in the
price. Customers see it as "searches left"; searches pause when it runs out. New companies start on
Beta (free, everything included) for 30 days, then pick a paid plan on the Billing page.
"""

import math
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import MONTHLY_API_BUDGET_USD
from app.models import Account, Organization

# searches: ZIP x business-type searches a month (None = no count). allowance_usd: a cap on the Claude cost
# (scoring, drafts) each month, as a safety net. nightly_max: most searches per night.
# email: Gmail features (Emailed tags, quiet follow-ups, drafts, Monday digest). close: Close CRM connection.
# max_zips / max_industries: territory size ("unlimited" searches within it).
# Since 2026-10-28 one plan is sold: "pro", $49/month with everything. Its $6.50 Claude cap keeps a 77% margin
# at full use (640 searches x ~$0.006 = ~$3.84, the rest covers drafts, reasons to reach out and re-scores).
MAX_TYPES = 6  # business types in a territory (setup, My business), like one Find leads search; the owner has no cap
PLANS = {
    # Free 30-day Beta (/signup): searches stop once it has found TRIAL_LEADS leads, so testers subscribe to keep going.
    "beta": {"label": "Beta", "price": 0, "searches": 380, "allowance_usd": 15.0, "nightly_max": 20, "email": True, "close": True, "max_industries": MAX_TYPES,
             "max_leads": 1000},
    # The Beta without its lead cap, given by the owner on /beta (e.g. a tester promised as many leads as they can
    # find). Same 30 days from when their Beta started, then searches pause like any Beta.
    "comp": {"label": "Beta (no lead limit)", "price": 0, "searches": 640, "allowance_usd": 15.0, "nightly_max": 30, "email": True,
             "close": True, "max_industries": MAX_TYPES},
    "pro": {"label": "Plug Employ", "price": 49, "searches": 640, "allowance_usd": 6.5, "nightly_max": 30, "email": True, "close": True, "max_industries": MAX_TYPES},
    # Sign-ups from the /try link (email campaign): one run of up to 3 ZIPs x 2 business types, ever. The top
    # FREE_SHOWN leads show in full; the rest are locked until they subscribe ($49 pop-up).
    "free": {"label": "Free search", "price": 0, "searches": 6, "lifetime": True, "allowance_usd": 1.0, "nightly_max": 0,
             "email": False, "close": False, "max_zips": 3, "max_industries": 2},
    # Earlier plans, kept for companies already on them. Not offered on the Billing page.
    "personal": {"label": "Standard", "price": 99, "searches": 380, "allowance_usd": 15.0, "nightly_max": 20, "email": False, "close": False, "max_industries": MAX_TYPES},
    "premium": {"label": "Premium", "price": 299, "searches": 1400, "allowance_usd": 55.0, "nightly_max": 50, "email": True, "close": True,
                "max_zips": 20, "max_industries": MAX_TYPES, "unlimited": True},
    "founding": {"label": "Founding member", "price": 79, "searches": 380, "allowance_usd": 15.0, "nightly_max": 20, "email": True, "close": True, "max_industries": MAX_TYPES},
    "wholesale": {"label": "Wholesale (per publisher)", "price": 60, "searches": 256, "allowance_usd": 10.0, "nightly_max": 20, "email": True, "close": True, "max_industries": MAX_TYPES},
    "owner": {"label": "Owner", "price": 0, "searches": None, "allowance_usd": None, "nightly_max": 100, "email": True, "close": True},  # only the .env cap applies
}
EMAIL_PLAN_MSG = "Gmail features are included in the $49 Plug Employ plan. Switch on the Billing page."
TRIAL_DAYS = 30  # a company that hasn't subscribed gets this long, then searches pause
# Searches come from Overture's free open data; what a search costs is Claude scoring the leads it adds.
SCORING_COST_PER_SEARCH = 0.006  # measured ~$0.004 for Google's 20 results; Overture adds up to 30
SEARCH_SERVICES = ("google_places_text_search", "overture_search")  # api_usage rows that count as a search
WARN_AT = 0.8


FREE_SHOWN = 20  # a Free search shows its best-scored leads in full


def locked_ids(db: Session, account: Account | None) -> set[int]:
    """Leads a Free search company can't open until it subscribes: everything past its top FREE_SHOWN by score
    (leads flagged "May be closed" count after all the others).
    Deleted leads keep their place, so deleting a lead never unlocks another."""
    from sqlalchemy import select
    from app.models import Lead
    org = _org(db, account) if account else None
    if org is not None and trial_over(org):  # the free month ended without a subscription: every lead locks
        return set(db.scalars(select(Lead.id).where(
            Lead.account_id == account.id, Lead.status != "Sold", Lead.source != "import")))  # their own clients stay
    if org is None or org.plan_tier != "free":
        return set()
    ids = db.scalars(select(Lead.id).where(Lead.account_id == account.id)  # "May be closed" never takes a top spot
                     .order_by(Lead.closed_reason != "", Lead.score.desc().nulls_last(), Lead.id)).all()
    return set(ids[FREE_SHOWN:])


def _org(db: Session, account: Account) -> Organization | None:
    return db.get(Organization, account.org_id) if account and account.org_id else None


def plan_for(db: Session, account: Account) -> dict:
    org = _org(db, account)
    return PLANS.get(org.plan_tier if org else "personal", PLANS["personal"])


def trial_start(org: Organization) -> datetime | None:
    """When the free 30 days began: sign-up, or when the owner moved a free search company to Beta."""
    return org.trial_started_at or org.created_at


FREE_MONTH_TIERS = ("beta", "comp")  # never paid: subscribing moves a company to "pro"


def on_free_month(org: Organization) -> bool:
    """A Beta company that isn't paying. Its billing field may not say "trial": the first "Lift lead limit" (Nov 11)
    set it to "comp" with no end date (Teri Preas), and it could say "cancelled". It gets the same 30 days either way."""
    return org.plan_tier in FREE_MONTH_TIERS and org.plan != "active"


def searches_cancelled(org: Organization | None) -> bool:
    """A paid subscription that was cancelled: searches pause (a Beta company's 30 days decide that instead)."""
    return bool(org and org.plan == "cancelled" and not on_free_month(org))


def trial_ends(org: Organization) -> datetime | None:
    """When an unpaid company's free time runs out (None once they subscribe, or for the owner)."""
    if org.plan_tier in ("owner", "free") or trial_start(org) is None:  # free: its one search is the limit
        return None
    if org.plan != "trial" and not on_free_month(org):
        return None
    return trial_start(org).astimezone(timezone.utc) + timedelta(days=TRIAL_DAYS)  # in UTC: daylight saving can't add an hour


def trial_over(org: Organization | None) -> bool:
    ends = trial_ends(org) if org else None
    return ends is not None and datetime.now(timezone.utc) >= ends


def has_close(db: Session, account: Account) -> bool:
    """Whether this account's plan includes the Close CRM connection (not once the free month has ended:
    sending leads to Close would hand out the locked ones)."""
    return bool(account) and plan_for(db, account).get("close", False) and not trial_over(_org(db, account))


def has_email(db: Session, account: Account) -> bool:
    """Whether this account's plan includes the Gmail features (drafts, digest, Emailed tags), which stop with
    the locked leads once the free month has ended."""
    return bool(account) and plan_for(db, account)["email"] and not trial_over(_org(db, account))


LOCK_WARN_DAYS = 5  # a countdown shows this many days before an unpaid company's leads lock


def locks_soon(org: Organization | None) -> datetime | None:
    """When this company's leads lock, if that's within LOCK_WARN_DAYS (None otherwise, or once locked)."""
    ends = trial_ends(org) if org else None
    now = datetime.now(timezone.utc)
    return ends if ends and now < ends <= now + timedelta(days=LOCK_WARN_DAYS) else None


def territory_error(plan: dict, zips: list[str], industries: list[str] | None = None) -> str:
    """A message when a plan's ZIP or business-type limit is exceeded, else ""."""
    if plan.get("max_zips") and len(zips) > plan["max_zips"]:
        n = plan["max_zips"]
        return f"The {plan['label']} plan covers up to {n} ZIP code{'s' if n != 1 else ''}. You entered {len(zips)}."
    if industries is not None and plan.get("max_industries") and len(industries) > plan["max_industries"]:
        n = plan["max_industries"]
        return (f"The {plan['label']} plan covers up to {n} business type{'s' if n != 1 else ''}. "
                f"You picked {len(industries)}.")
    return ""


def monthly_limit(db: Session, account: Account) -> float:
    org = _org(db, account)
    if org and (searches_cancelled(org) or trial_over(org)):
        return 0.0  # no active subscription: searches pause, everything else keeps working
    allowance = plan_for(db, account)["allowance_usd"]
    return MONTHLY_API_BUDGET_USD if allowance is None else allowance


def searches_this_month(db: Session, account_id: int, ever: bool = False) -> int:
    """Searches run this month (or ever, for the one-time Free search)."""
    from sqlalchemy import func, select
    from app.models import ApiUsage
    from app.places import month_start
    q = select(func.count()).select_from(ApiUsage).where(
        ApiUsage.account_id == account_id, ApiUsage.service.in_(SEARCH_SERVICES))
    return db.scalar(q if ever else q.where(ApiUsage.created_at >= month_start())) or 0


def first_leads_at(db: Session, account_id: int) -> datetime | None:
    """When this account's first search finished (leads found, read and scored): a starter or nightly batch
    that searched something, or a Find leads search."""
    from sqlalchemy import func, select
    from app.models import NightlyRun, SearchJob
    times = [db.scalar(select(func.min(NightlyRun.finished_at)).where(
                 NightlyRun.account_id == account_id, NightlyRun.searches > 0)),
             db.scalar(select(func.min(SearchJob.finished_at)).where(
                 SearchJob.account_id == account_id, SearchJob.status == "done"))]
    times = [t for t in times if t]
    return min(times) if times else None


def leads_found(db: Session, account_id: int) -> int:
    """Leads this account's searches have added, ever (deleted ones count; imported clients don't)."""
    from sqlalchemy import func, select
    from app.models import Lead
    return db.scalar(select(func.count()).select_from(Lead).where(
        Lead.account_id == account_id, Lead.source != "import")) or 0


def leads_room(db: Session, account: Account) -> int | None:
    """How many more leads the plan's lead cap allows (None = no cap)."""
    cap = plan_for(db, account).get("max_leads")
    return None if cap is None else max(0, cap - leads_found(db, account.id))


def usage(db: Session, account: Account) -> dict:
    """What the account has used and has left this month: searches, and the Claude cost (owner only sees $)."""
    from app.places import spent_this_month
    plan, org = plan_for(db, account), _org(db, account)
    limit, spent = monthly_limit(db, account), spent_this_month(db, account.id)
    paused = bool(org and (searches_cancelled(org) or trial_over(org)))
    total = None if plan["searches"] is None else (0 if paused else plan["searches"])
    used = searches_this_month(db, account.id, ever=plan.get("lifetime", False))
    left = None if total is None else max(0, total - used)
    room = leads_room(db, account)
    if room == 0:
        left = 0  # the plan's lead cap is reached: no more searches until they subscribe
    return {"leads_cap": plan.get("max_leads"), "leads_left": room, "leads_cap_hit": room == 0,
            "limit": limit, "spent": spent, "left": max(0.0, limit - spent),
            "pct": 1.0 if room == 0 else (used / total if total else 1.0) if total is not None else 0.0,
            "searches_total": total, "searches_used": used, "searches_left": left,
            "plan": plan, "trial_over": trial_over(org), "trial_ends": trial_ends(org) if org else None}


# Starts of the plan-limit messages places.check_search / check_budget raise (kept on a stopped search or nightly run).
LIMIT_MESSAGES = ("You've found your", "Your free trial has ended", "This month's search", "You've used your free search")


def current_error(error: str | None, allow: dict | None) -> str | None:
    """A saved search error, unless it's a plan-limit message that no longer applies (e.g. "You've found your
    1,000 free leads" from the Beta, after subscribing): then None, so it doesn't sit beside "640 searches left"."""
    if not error or not allow or not error.startswith(LIMIT_MESSAGES):
        return error
    can_search = not allow["trial_over"] and (allow["searches_left"] is None or allow["searches_left"] > 0)
    return None if can_search else error


def nightly_quota(db: Session, account: Account, per_night: int, today: date | None = None) -> int:
    """Spread what's left evenly over the rest of the month, never more than the nightly setting."""
    today = today or date.today()
    next_month = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    days_left = max(1, (next_month - today).days)
    per_night = min(per_night, plan_for(db, account)["nightly_max"])
    left = usage(db, account)["searches_left"]
    if left is None:  # no monthly count (owner)
        return per_night
    return max(0, min(per_night, math.ceil(left / days_left)))

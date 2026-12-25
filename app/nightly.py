"""Overnight lead search: runs a batch of Google searches, then scores new leads with Claude.

The scheduler checks every 15 minutes. If an account's run time has passed today and it hasn't
run yet (for example, the Mac was asleep at 2 a.m.), it runs then.
"""

import ctypes
import gc
import logging
import sys
import threading
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import billing, close_crm, closed, contacts, digest, foursquare, gmail, local_pages, new_in_area, overture, places, plans, scoring, signals, website
from app.config import ANTHROPIC_API_KEY
from app.db import engine
from app.models import Account, ApiUsage, Lead, NightlyRun, NightlySettings, Organization

log = logging.getLogger("nightly")
_locks: dict[int, threading.Lock] = {}  # one batch at a time per account; different accounts run side by side
_locks_guard = threading.Lock()


def _account_lock(account_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(account_id, threading.Lock())


def get_settings(db: Session, account_id: int) -> NightlySettings:
    s = db.scalars(select(NightlySettings).where(NightlySettings.account_id == account_id)).first()
    if s is None:
        s = NightlySettings(account_id=account_id, enabled=False, run_hour=2, searches_per_night=20)
        db.add(s)
        db.commit()
    return s


def next_pairs(db: Session, s: NightlySettings) -> list[tuple[str, str]]:
    """The next ZIP + industry searches, skipping ones done in the last 30 days."""
    done = places.recently_searched(db, s.account_id)
    account = db.get(Account, s.account_id)
    zips, inds = account.zip_list, account.industry_list  # saved on Find leads
    pairs = [(z, i) for z in zips for i in inds if f"{i} in {z}" not in done]
    return pairs[: s.searches_per_night]


def run_for_account(account_id: int, max_searches: int | None = None) -> NightlyRun:
    """Run one batch now. Only one batch per account runs at a time (the memory-heavy Overture read has its own line)."""
    with _account_lock(account_id), Session(engine) as db:
        s = get_settings(db, account_id)
        run = NightlyRun(account_id=account_id)
        db.add(run)
        db.commit()
        try:
            account = db.get(Account, account_id)
            # Free month over: nothing new is searched, read or scored (their leads are locked). The checks on the
            # leads they have still run.
            ended = plans.trial_over(db.get(Organization, account.org_id) if account.org_id else None)
            if ended:
                limit = 0
            elif max_searches is None:  # nightly: spread the plan's allowance over the month
                limit = plans.nightly_quota(db, account, s.searches_per_night)
            else:  # starter search: as many as asked, within what's left
                left = plans.usage(db, account)["searches_left"]
                limit = max_searches if left is None else min(max_searches, left)
            for z, ind in next_pairs(db, s)[:limit]:
                stats = overture.search_and_save(db, account_id, z, ind)
                run.searches += 1
                run.added += stats["added"]
            db.commit()  # keep the counts even if a later step fails and rolls back
            try:
                gmail.check_account(db, account_id)
            except gmail.GmailExpired as exc:  # disconnected; they see "Reconnect Gmail"
                log.warning("Account %s: %s", account_id, exc)
            except Exception:  # a Gmail hiccup shouldn't stop the lead search
                log.exception("Gmail check failed")
            if not ended:
                website.check_unchecked(db, account_id, limit=1000)
                if ANTHROPIC_API_KEY:
                    scoring.score_unscored(db, account_id, limit=1000)
            contacts.check_emails(db, account_id)  # before Close: emails whose domain can't receive mail come off
            if close_crm.enabled_for(db, account):
                try:
                    client = close_crm.client_for(db, account)
                    close_crm.sync_back(db, account_id, client)
                    if account.close_auto_send:
                        unsent = close_crm.unsent_query(account_id, account.close_confirmed_only)
                        close_crm.send_leads(db, db.scalars(unsent).all(), client)  # every lead with a (confirmed) phone
                except Exception:  # a Close hiccup shouldn't stop the lead search
                    log.exception("Close sync failed")
                    db.rollback()
            try:
                if max_searches is None and not ended:  # nightly only; a starter search shouldn't wait on this
                    local_pages.check_account(db, account_id)  # ribbon cuttings, new chamber members (weekly)
                    new_in_area.check_account(db, account)  # businesses new in Overture's latest release (monthly)
                    website.check_unchecked(db, account_id, limit=1000)  # leads those pages added
                    if ANTHROPIC_API_KEY:
                        scoring.score_unscored(db, account_id, limit=1000)
                    signals.check_account(db, account_id)  # reasons to reach out, from websites
            except Exception:
                log.exception("Reasons-to-reach-out check failed")
                db.rollback()
            try:
                closed.check_account(db, account_id)  # "May be closed": second looks, weekly re-looks, monthly sweep
            except Exception:
                log.exception("May-be-closed check failed")
                db.rollback()
        except Exception as exc:  # keep the error for the morning summary
            log.exception("Nightly run failed")
            run.error = str(exc).splitlines()[0][:500]
        run.high_scores = db.scalar(select(func.count()).select_from(Lead).where(
            Lead.account_id == account_id, Lead.deleted_at.is_(None), Lead.created_at >= run.started_at, Lead.score >= 8)) or 0
        run.finished_at = func.now()
        db.commit()
        db.refresh(run)
        return run


def due_accounts(db: Session, now: datetime) -> list[int]:
    """Accounts whose run time has passed today and that haven't run since then."""
    due = []
    for s in db.scalars(select(NightlySettings).where(NightlySettings.enabled.is_(True))):
        scheduled = now.replace(hour=s.run_hour, minute=0, second=0, microsecond=0)
        if now < scheduled:
            continue
        last = db.scalar(select(func.max(NightlyRun.started_at)).where(NightlyRun.account_id == s.account_id))
        if last is None or last < scheduled:
            due.append(s.account_id)
    return due


NIGHTLY_LOCK_ID = 734221  # any fixed number; shared by every copy of the app


def free_memory() -> None:
    """After the nightly run: let go of the map data it read for every account and hand the memory back to the
    server, so each night starts from the same level instead of a little higher (Render, 2 GB, ran out on
    2026-12-21 and 2026-12-24)."""
    overture.forget()
    foursquare.forget()
    gc.collect()
    if sys.platform == "linux":  # Linux keeps freed memory for the app unless asked
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):  # another kind of Linux: nothing to ask
            pass


def check_and_run():
    """Run due accounts. A database lock stops two copies of the app from both running."""
    with engine.connect() as conn:
        if not conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": NIGHTLY_LOCK_ID}):
            return
        try:
            with Session(engine) as db:
                ids = due_accounts(db, datetime.now().astimezone())
            for account_id in ids:
                run_for_account(account_id)
            with Session(engine) as db:  # "May be closed" for every account, about once a day
                with_leads = list(db.scalars(select(Lead.account_id).where(Lead.deleted_at.is_(None)).distinct()))
            closed.check_daily([a for a in with_leads if a not in ids])
            if ids:
                free_memory()
            if billing.configured():
                with Session(engine) as db:
                    try:
                        billing.sync_all(db)  # cancellations and failed payments
                    except Exception:
                        log.exception("Stripe sync failed")
            with Session(engine) as db:
                for account_id in digest.due_accounts(db, datetime.now().astimezone()):
                    try:
                        digest.send(db, account_id)
                    except Exception:
                        log.exception("Monday digest failed")
                        db.rollback()
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": NIGHTLY_LOCK_ID})


def start_scheduler() -> BackgroundScheduler:
    sched = BackgroundScheduler()
    sched.add_job(check_and_run, "interval", minutes=15, next_run_time=datetime.now(), max_instances=1, coalesce=True)
    sched.start()
    return sched

"""Contact details the caller can trust: emails from the business's own website, and email addresses that can't
receive mail taken off. (Phone numbers: app/phones.py.)

- The map listing's email is often an old one from a Facebook page, so an email on the business's own website wins.
  Only addresses at the website's own domain, or a free mailbox (gmail.com...), count: others are usually the web
  designer's. Emails a site hides from automatic readers are left alone.
- An email whose domain doesn't exist or says it takes no mail is removed (kept in bad_emails, shown as text). This
  asks a public DNS service about the domain only, never the address. It can't tell whether one mailbox is closed.
- An email someone marked "Bad email" goes to bad_emails too, and never comes back from a later check.
- Imported clients and Sold leads keep the email they have.
"""

import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import phones
from app.gmail import site_domain
from app.models import Lead

log = logging.getLogger(__name__)

EMAIL_MARK = "[email: "  # website._full_text writes mailto: links like this, so they come first
_EMAIL = re.compile(r"(?<![\w.%+-])([a-z0-9][a-z0-9._%+-]{0,63}@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,15})(?![\w@-])", re.I)
FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "aol.com", "icloud.com", "comcast.net", "att.net",
             "bellsouth.net", "sbcglobal.net", "verizon.net", "msn.com", "live.com", "me.com", "ymail.com", "charter.net",
             "cox.net", "earthlink.net", "protonmail.com", "proton.me", "mac.com"}
_PLACEHOLDER = re.compile(r"^(your|you|name|user|username|someone|example|test|email|youremail|yourname|no-?reply|do-?not-?reply)@", re.I)
_LAST_CHOICE = re.compile(r"^(careers?|jobs?|hr|privacy|legal|webmaster|abuse|press|accessibility|billing)@", re.I)
_IMAGE = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")  # "logo@2x.png" is a file name
DNS_URL = "https://cloudflare-dns.com/dns-query"
RECHECK = timedelta(days=30)
PARALLEL = 8
READS_PER_RUN = 300  # leads found before this existed: their websites are read again a few hundred a night


def now() -> datetime:
    return datetime.now(timezone.utc)


def removed(lead: Lead) -> set[str]:
    return {e for e in (getattr(lead, "bad_emails", "") or "").split(",") if e}


def on_site(text: str) -> list[str]:
    """Email addresses in the website text (lower case), mailto: links first, then in page order."""
    linked, plain = [], []
    for m in _EMAIL.finditer(text or ""):
        (linked if text[: m.start()].endswith(EMAIL_MARK) else plain).append(m.group(1).lower())
    return [e for e in dict.fromkeys(linked + plain) if not _PLACEHOLDER.match(e)
            and not e.endswith(_IMAGE)]


def best(emails: list[str], website: str) -> str:
    """The business's own address among those on its website, or ""."""
    own = site_domain(website)

    def is_own(e: str) -> bool:
        d = e.split("@")[1]
        return bool(own) and (d == own or d.endswith("." + own) or own.endswith("." + d))
    good = [e for e in emails if is_own(e) or e.split("@")[1] in FREE_MAIL]
    good.sort(key=lambda e: (bool(_LAST_CHOICE.match(e)), not is_own(e)))  # stable: page order within each group
    return good[0] if good else ""


def keeps_email(lead: Lead) -> bool:
    """Emails we don't touch: the customer's own client list, and customers they've sold."""
    return lead.source == "import" or lead.status == "Sold"


def email_from_site(lead: Lead) -> bool:
    """Use the website's email when it has one. True if the lead's email changed."""
    found = [e for e in on_site(lead.website_text) if e not in removed(lead)]
    if lead.email and lead.email.lower() in found:
        lead.email_source = "website"  # the website lists the same one
        return False
    pick = best(found, lead.website or "")
    if not pick or (lead.email and keeps_email(lead)):
        return False
    lead.email, lead.email_source, lead.email_checked_at = pick, "website", None
    return True


def from_site(lead: Lead) -> None:
    """After the lead's website was read: its email, and what it says about the phone number."""
    phones.from_site(lead)
    email_from_site(lead)
    lead.contacts_checked_at = now()


def remove_email(lead: Lead) -> None:
    """Take the email off (kept in bad_emails) and use another one from the website if there is one."""
    lead.bad_emails = ",".join([*sorted(removed(lead)), lead.email.lower()])
    lead.email, lead.email_source, lead.email_checked_at = "", "", None
    email_from_site(lead)


def takes_mail(domain: str) -> bool | None:
    """False when the domain doesn't exist or says it accepts no mail, True when it can, None when we couldn't find
    out (the email stays). Kept separate so tests can replace it."""
    if domain in FREE_MAIL:
        return True
    try:
        r = httpx.get(DNS_URL, params={"name": domain, "type": "MX"}, headers={"accept": "application/dns-json"}, timeout=8)
        r.raise_for_status()
        answer = r.json()
    except (httpx.HTTPError, ValueError):
        return None
    if answer.get("Status") == 3:  # no such domain
        return False
    if answer.get("Status") != 0:
        return None
    servers = [a.get("data", "").split() for a in answer.get("Answer", []) if a.get("type") == 15]
    if servers and all(s[-1:] == ["."] for s in servers):  # "null MX": this domain takes no mail
        return False
    return True  # no mail server listed: mail goes to the website's server, which may well accept it


def check_emails(db: Session, account_id: int, limit: int = 2000) -> dict:
    """Take off emails whose domain can't receive mail (new ones now, the rest about monthly)."""
    stats = {"checked": 0, "removed": 0}
    for _ in range(2):  # twice: an email taken from the website in place of a dead one is checked too
        leads = db.scalars(select(Lead).where(
            Lead.account_id == account_id, Lead.deleted_at.is_(None), Lead.email != "", Lead.source != "import",
            Lead.status != "Sold", or_(Lead.email_checked_at.is_(None), Lead.email_checked_at < now() - RECHECK))
            .order_by(Lead.id).limit(limit)).all()
        by_domain: dict[str, list[Lead]] = {}
        for lead in leads:
            by_domain.setdefault(lead.email.rsplit("@", 1)[-1].strip().lower(), []).append(lead)
        if not by_domain:
            break
        with ThreadPoolExecutor(min(PARALLEL, len(by_domain))) as pool:
            for (domain, group), ok in zip(by_domain.items(), pool.map(lambda d: takes_mail(d) if "." in d else False, by_domain)):
                for lead in group:
                    if ok is None:
                        continue  # couldn't find out: looked at again next time
                    stats["checked"] += 1
                    lead.email_checked_at = now()
                    if not ok:
                        remove_email(lead)
                        stats["removed"] += 1
        db.commit()
    return stats


def _read(url: str) -> tuple[str, str, str]:
    """Kept separate so tests can replace it."""
    from app import website
    return website._read(url)


def check_account(db: Session, account_id: int, limit: int = READS_PER_RUN) -> dict:
    """Leads whose website was read before emails and confirmed phones existed: read it again (not yet in Close and
    best scores first), then check every email that's due."""
    stats = {"read": 0}
    leads = db.scalars(select(Lead).where(
        Lead.account_id == account_id, Lead.deleted_at.is_(None), Lead.website != "", Lead.website_status == "ok",
        Lead.contacts_checked_at.is_(None))
        .order_by(Lead.close_lead_id != "", Lead.score.desc().nulls_last(), Lead.id).limit(limit)).all()
    if leads:
        with ThreadPoolExecutor(min(PARALLEL, len(leads))) as pool:
            reading = {pool.submit(_read, lead.website): lead for lead in leads}  # only URLs go to the threads
            for future in as_completed(reading):
                lead, (status, text, about) = reading[future], future.result()
                if status == "ok":
                    lead.website_text, lead.website_about_url = text, about
                    from_site(lead)
                lead.contacts_checked_at = now()  # a site that's gone or down is for the "May be closed" checks
                db.commit()
                stats["read"] += 1
    return stats | check_emails(db, account_id)

"""A second phone number from the business's own website (map data is sometimes out of date).

When the website lists a local number that isn't the lead's, it's saved as Other phone, so the caller has a second
number to try. The main phone stays the map listing's: a check of real leads showed many websites belong to a
salon-suite building, a franchise head office or a loan officer elsewhere, so the website's number isn't always the
business's own. A lead with no phone gets the website's as its phone. The website's first "call us" (tel:) link is
used, else the first number on the page. 800-type numbers and numbers labelled fax are never used.

Confirmed phone (phone_confirmed) = two sources that don't copy each other list the same number: the map listing and
the business's website, or the map listing and Foursquare (not when Foursquare supplied the listing). When the website
and Foursquare agree with each other but not with the listing, their number becomes the main one. It means the number
is very likely current, not that anyone called it.
"""

import re
from datetime import datetime, timezone

from app.models import Lead

TOLL_FREE = {"800", "888", "877", "866", "855", "844", "833"}
TEL_MARK = "[phone: "  # website.html_to_text writes tel: links like this, so they come first
_NUMBER = re.compile(r"(?<![\d-])(?:\+?1[\s.\-]?)?\(?([2-9]\d{2})\)?[\s.\-]{0,2}([2-9]\d{2})[\s.\-]([0-9]{4})(?![\d-])")
_FAX = re.compile(r"\bfax\b|\bf\s*[:.]\s*$|\bfacsimile\b", re.I)


def key(phone: str) -> str:
    """The 10-digit US number, or "" if it isn't one."""
    digits = "".join(c for c in phone or "" if c.isdigit())
    if len(digits) == 11 and digits[0] == "1":
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


def stored(digits: str) -> str:
    """Saved the way Overture's numbers are (+1 and ten digits)."""
    return "+1" + digits


def on_site(text: str) -> list[str]:
    """Phone numbers in the website text, tel: links first, then in page order; fax numbers left out."""
    tel, plain = [], []
    for m in _NUMBER.finditer(text or ""):
        before = text[max(0, m.start() - 25):m.start()]
        if _FAX.search(re.split(r"\d", before)[-1]):  # the words since the previous number
            continue
        n = "".join(m.groups())
        (tel if before.endswith(TEL_MARK) else plain).append(n)
    out = []
    for n in tel + plain:
        if n not in out:
            out.append(n)
    return out


def wrong(lead: Lead) -> set[str]:
    """Numbers someone marked "Wrong number" on this lead: never used again."""
    return {n for n in (getattr(lead, "bad_phones", "") or "").split(",") if n}


def use_other(lead: Lead, confirmed_by: str) -> None:
    """Two sources agree on Other phone and not on the main one: swap them."""
    old, source = lead.phone, lead.phone_source or "map"
    lead.phone, lead.phone_source = lead.other_phone, lead.other_phone_source
    lead.other_phone, lead.other_phone_source = old, source
    lead.phone_confirmed = confirmed_by


def from_site(lead: Lead) -> bool:
    """Compare the lead's numbers with the website text already read: confirm the phone when the website lists it too,
    else fill Other phone (or the phone, when there is none). True if a number changed."""
    found = [n for n in on_site(lead.website_text) if n not in wrong(lead)]
    ours, other = key(lead.phone), key(lead.other_phone)
    if not found:
        return False
    if ours and ours in found:
        if lead.phone_source != "website":  # a number that came from the website can't confirm itself
            lead.phone_confirmed = "website"
        return False
    if other:
        if other in found and lead.other_phone_source == "foursquare" and not lead.close_lead_id:
            use_other(lead, "website")
            return True
        return False  # already done
    local = [n for n in found if n[:3] not in TOLL_FREE]
    if not local:
        return False  # only a national line: the local number stays
    site = stored(local[0])
    if not ours:
        lead.phone, lead.phone_source = site, "website"
    else:
        lead.other_phone, lead.other_phone_source = site, "website"
    return True


def mark_wrong(lead: Lead, number: str) -> bool:
    """Someone called and it's the wrong number: take it off for good; Other phone moves up when it was the main one."""
    digits = key(number)
    if not number or number not in (lead.phone, lead.other_phone):
        return False
    lead.bad_phones = ",".join([*sorted(wrong(lead)), digits or number.replace(",", " ")])
    lead.phone_reported_at = datetime.now(timezone.utc)
    if number == lead.phone:
        lead.phone_reported_confirmed = lead.phone_reported_confirmed or bool(lead.phone_confirmed)
        lead.phone, lead.phone_confirmed = lead.other_phone, ""
        lead.phone_source = "" if lead.other_phone_source == "map" else lead.other_phone_source
    lead.other_phone, lead.other_phone_source = "", ""
    return True

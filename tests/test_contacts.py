"""Emails from websites, dead email domains, confirmed phones, Wrong number / Bad email (no network)."""

from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import close_crm, contacts, foursquare, phones, website
from app.db import engine
from app.main import app
from app.models import Account, Lead
from tests.conftest import login_as


def lead(**kw):
    base = dict(business_name="Oak Dental", phone="+18655550100", phone_source="", other_phone="", other_phone_source="",
                phone_confirmed="", listing_source="meta", bad_phones="", bad_emails="", email="", email_source="", website="https://www.oakdental.com",
                website_text="", email_checked_at=None, source="", status="New", close_lead_id="")
    return Lead(**{**base, **kw})


def test_emails_in_a_website_mailto_first_and_junk_skipped():
    html = ('<p>hello@oakdental.com logo@2x.png you@example.com</p><a href="mailto:Info%40OakDental.com?subject=Hi">Email us</a>')
    assert contacts.on_site(website.html_to_text(html)) == ["info@oakdental.com", "hello@oakdental.com"]


def test_only_the_businesss_own_or_a_free_mailbox_counts():
    best = contacts.best
    assert best(["studio@webdesigner.com"], "https://oakdental.com") == ""
    assert best(["oak@gmail.com", "info@oakdental.com"], "https://www.oakdental.com") == "info@oakdental.com"
    assert best(["careers@oakdental.com", "oak@gmail.com"], "https://oakdental.com") == "oak@gmail.com"


def test_website_email_replaces_the_listings_but_not_a_clients():
    text = "Write to info@oakdental.com"
    l = lead(email="old@aol.com", website_text=text)
    assert contacts.email_from_site(l) and (l.email, l.email_source) == ("info@oakdental.com", "website")
    same = lead(email="Info@OakDental.com", website_text=text)
    assert not contacts.email_from_site(same) and same.email_source == "website"
    for kept in (lead(email="old@aol.com", website_text=text, source="import"), lead(email="old@aol.com", website_text=text, status="Sold")):
        assert not contacts.email_from_site(kept) and kept.email == "old@aol.com"


@pytest.mark.parametrize("answer,expected", [
    ({"Status": 3}, False), ({"Status": 2}, None), ({"Status": 0}, True),
    ({"Status": 0, "Answer": [{"type": 15, "data": "0 ."}]}, False),
    ({"Status": 0, "Answer": [{"type": 15, "data": "10 mx.oak.com."}]}, True)])
def test_domain_answers(monkeypatch, answer, expected):
    monkeypatch.undo()  # the real lookup, with a fake answer
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(200, json=answer, request=httpx.Request("GET", url)))
    assert contacts.takes_mail("oak.com") is expected


def test_phone_confirmed_by_the_website():
    l = lead(website_text="Call 865-555-0100")
    assert not phones.from_site(l) and l.phone_confirmed == "website"
    own = lead(phone="", website_text="Call 865-555-0100")
    phones.from_site(own)
    phones.from_site(own)
    assert own.phone and own.phone_confirmed == ""  # a number from the website can't confirm itself


def test_foursquare_confirms_only_listings_it_didnt_supply():
    match = dict(name="Oak Dental", phone="8655550100", website="", closed=False)
    for source, expected in (("meta", "foursquare"), ("Foursquare", ""), ("", "")):
        l = lead(listing_source=source)
        foursquare.other_phone(l, match)
        assert l.phone_confirmed == expected
    l = lead()
    foursquare.other_phone(l, {**match, "name": "Quick Lube"})  # same number, another business
    assert l.phone_confirmed == ""


def test_website_and_foursquare_outvote_the_listing():
    l = lead(website_text="Call 865-555-0177")
    foursquare.other_phone(l, dict(name="Oak Dental", phone="8655550177", website="", closed=False))
    phones.from_site(l)
    assert (l.phone, l.other_phone, l.other_phone_source, l.phone_confirmed) == ("+18655550177", "+18655550100", "map", "website")


def test_wrong_number_never_comes_back():
    l = lead(other_phone="+18655550177", other_phone_source="website", phone_confirmed="foursquare", website_text="Call 865-555-0100")
    assert phones.mark_wrong(l, "+18655550100")
    assert (l.phone, l.phone_source, l.other_phone, l.phone_confirmed) == ("+18655550177", "website", "", "")
    assert l.phone_reported_at and l.phone_reported_confirmed
    phones.from_site(l)
    foursquare.other_phone(l, dict(name="Oak Dental", phone="8655550100", website="", closed=False))
    assert l.other_phone == ""


def test_email_and_phone_below_the_kept_text_and_on_the_contact_page(monkeypatch):
    home = "<p>" + "Dentistry for all. " * 600 + '</p><a href="/contact">Contact</a><footer>865-555-0100</footer>'
    sites = {"/": home, "/contact": '<a href="mailto:info@oakdental.com">Email</a>'}
    asked = []

    def answer(request):
        asked.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-type": "text/html"}, text=sites[request.url.path])
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    status, text, _ = website.fetch_site("https://oakdental.com/")
    assert status == "ok" and len(text) <= website.MAX_TEXT and "/contact" in asked
    assert contacts.on_site(text) == ["info@oakdental.com"] and phones.on_site(text) == ["8655550100"]


@pytest.fixture
def ids():
    with Session(engine) as db:
        a = Account(name="Test: Contacts")
        db.add(a)
        db.flush()
        rows = [lead(account_id=a.id, business_name="Sure Spa", email="x@dead.example", phone_confirmed="website", score=8, website_status="ok"),
                lead(account_id=a.id, business_name="Maybe Spa", phone="+18655550101", email="y@alive.example", score=7, website_status="ok"),
                lead(account_id=a.id, business_name="Client Spa", phone="+18655550102", email="z@dead.example", source="import", website="")]
        db.add_all(rows)
        db.commit()
        out = SimpleNamespace(a=a.id, sure=rows[0].id, maybe=rows[1].id, client=rows[2].id)
    yield out
    with Session(engine) as db:
        db.execute(delete(Account).where(Account.id == out.a))
        db.commit()


def test_dead_domains_come_off_and_older_leads_are_read_again(ids, monkeypatch):
    monkeypatch.setattr(contacts, "takes_mail", lambda d: d != "dead.example")
    monkeypatch.setattr(contacts, "_read", lambda url: ("ok", "Call 865-555-0101", ""))
    with Session(engine) as db:
        stats = contacts.check_account(db, ids.a)
        assert stats["read"] == 2 and stats["removed"] == 1
        sure, maybe, client = (db.get(Lead, i) for i in (ids.sure, ids.maybe, ids.client))
        assert (sure.email, sure.bad_emails) == ("", "x@dead.example")
        assert maybe.email == "y@alive.example" and maybe.phone_confirmed == "website"
        assert client.email == "z@dead.example"  # a customer's own client list is never touched
        assert contacts.check_account(db, ids.a)["read"] == 0  # done once


def test_filter_buttons_and_confirmed_only_sends(ids):
    c = TestClient(app)
    login_as(c, ids.a)
    page = c.get("/leads?confirmed=1").text
    assert "Sure Spa" in page and "Maybe Spa" not in page and "✓ Confirmed phone" in page
    assert "Phone confirmed" in c.get("/leads?export=csv&sort=name").text
    with Session(engine) as db:
        assert [l.id for l in db.scalars(close_crm.unsent_query(ids.a, True))] == [ids.sure]
        assert len(db.scalars(close_crm.unsent_query(ids.a)).all()) == 3
    page = c.post(f"/leads/{ids.sure}/wrong-number", data={"number": "+18655550100"}).text
    assert "Wrong number, removed: 8655550100" in page
    page = c.post(f"/leads/{ids.sure}/bad-email").text
    assert "x@dead.example" in page and "mailto:" not in page
    with Session(engine) as db:
        l = db.get(Lead, ids.sure)
        assert (l.phone, l.email, l.phone_confirmed) == ("", "", "") and l.email_reported_at and not close_crm.sendable(l)
        other = Account(name="Test: Contacts other")
        db.add(other)
        db.commit()
        other_id = other.id
    login_as(c, other_id)  # someone else's lead can't be marked
    assert c.post(f"/leads/{ids.maybe}/wrong-number", data={"number": "+18655550101"}).status_code == 404
    with Session(engine) as db:
        assert db.get(Lead, ids.maybe).phone == "+18655550101"
        db.execute(delete(Account).where(Account.id == other_id))
        db.commit()


def test_nightly_setting_is_saved(ids):
    c = TestClient(app)
    login_as(c, ids.a)
    c.post("/close/settings", data={"close_auto_send": "1", "close_confirmed_only": "1"})
    with Session(engine) as db:
        a = db.scalars(select(Account).where(Account.id == ids.a)).one()
        assert a.close_auto_send and a.close_confirmed_only

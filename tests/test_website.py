"""Checks the website reader and per-account limits (no real network, no cost)."""

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import places, scoring, website
from app.db import engine
from app.models import Account, ApiUsage, Lead


@pytest.fixture
def account_id():
    with Session(engine) as db:
        a = Account(name="Test: Website", monthly_budget_usd=1)
        db.add(a)
        db.flush()
        db.add_all([Lead(account_id=a.id, business_name="Has Site", website="https://example.com", score=9),
                    Lead(account_id=a.id, business_name="No Site", score=6)])
        db.commit()
        aid = a.id
    yield aid
    with Session(engine) as db:
        db.execute(delete(Account).where(Account.name.like("Test:%")))
        db.commit()


def test_html_to_text_drops_scripts():
    html = "<html><script>var x=1</script><h1>Family owned</h1> <p>Sponsor of the 5K</p></html>"
    assert website.html_to_text(html) == "Family owned Sponsor of the 5K"


def test_robots_blocks(monkeypatch):
    import httpx

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /\n")
        return httpx.Response(200, text="<p>hi</p>", headers={"content-type": "text/html"})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        assert website.robots_allows("https://example.com/", c) is False


def test_check_marks_leads_and_rescore(account_id, monkeypatch):
    monkeypatch.setattr(website, "fetch_site",
                        lambda url: ("ok", "Locally owned since 1990", "") if url else ("no_site", "", ""))
    with Session(engine) as db:
        stats = website.check_unchecked(db, account_id)
        assert stats["ok"] == 1 and stats["no_site"] == 1
        site = db.scalars(select(Lead).where(Lead.account_id == account_id, Lead.business_name == "Has Site")).one()
        assert site.score is None and "Locally owned" in scoring.describe(site)
        nosite = db.scalars(select(Lead).where(Lead.account_id == account_id, Lead.business_name == "No Site")).one()
        assert nosite.score == 6  # kept: nothing new to score with


def test_account_limit_stops_before_overall_cap(account_id):
    with Session(engine) as db:
        db.add(ApiUsage(account_id=account_id, service="claude_scoring", detail="x", est_cost_usd=14.99))
        db.commit()
        with pytest.raises(places.BudgetExceeded, match="allowance"):
            places.check_budget(db, account_id, 0.035)


def test_about_link_same_site_only():
    html = ('<a href="/about-us">About</a><a href="https://facebook.com/about">FB</a>'
            '<a href="/services">Services</a>')
    assert website.find_about_link(html, "https://www.glowspa.com/") == "https://www.glowspa.com/about-us"
    assert website.find_about_link('<a href="https://other.com/team">x</a>', "https://glowspa.com/") == ""


def test_garbled_page_is_skipped():
    assert website.html_to_text("\x00\x11\ufffd\ufffd" * 50) == ""
    assert website.html_to_text("<p>Fine\x00 text</p>") == "Fine text"


def test_huge_pages_stop_downloading():
    import gzip
    import httpx
    sent = []

    def endless():
        while True:
            sent.append(1)
            yield b"x" * 100_000

    def handler(request):
        if request.url.path == "/huge":
            return httpx.Response(200, headers={"content-type": "text/html"}, content=endless())
        if request.url.path == "/moved":
            return httpx.Response(302, headers={"location": "https://example.com/small"})
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8", "content-encoding": "gzip"},
                              content=gzip.compress("<p>Café</p>".encode()))
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as c:
        assert len(website.get(c, "https://example.com/huge").content) == website.MAX_DOWNLOAD
        assert len(sent) <= website.MAX_DOWNLOAD // 100_000 + 1  # the rest was never downloaded
        r = website.get(c, "https://example.com/moved")
        assert (r.text, str(r.url)) == ("<p>Café</p>", "https://example.com/small")
        r.raise_for_status()

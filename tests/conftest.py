"""Shared test helpers: sign a test client in as the owner of a given account."""

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import auth
from app.db import engine
from app.models import Account, Organization, User


def login_as(client, account_id: int, role: str = "owner") -> int:
    """Create (or reuse) a user for this account and put their session cookie on the client."""
    with Session(engine) as db:
        account = db.get(Account, account_id)
        if account.org_id is None:
            org = Organization(name=f"Test: org {account_id}")
            db.add(org)
            db.flush()
            account.org_id = org.id
        if account.setup_done_at is None:
            from datetime import datetime, timezone
            account.setup_done_at = datetime.now(timezone.utc)
        email = f"test-{account_id}-{role}@example.com"
        user = db.scalars(select(User).where(User.email == email)).first()
        if user is None:
            user = User(org_id=account.org_id, account_id=account_id, email=email, role=role)
            db.add(user)
        db.commit()
        client.cookies.set(auth.SESSION_COOKIE, auth.make_session(user.id))
        return user.id


def on_plan(account_id: int, tier: str) -> None:
    """Give an account its own test company on the given plan."""
    with Session(engine) as db:
        org = Organization(name=f"Test: {tier} org {account_id}", plan="active", plan_tier=tier)
        db.add(org)
        db.flush()
        db.get(Account, account_id).org_id = org.id
        db.commit()


@pytest.fixture(autouse=True, scope="session")
def _cleanup_test_orgs():
    yield
    with Session(engine) as db:
        db.execute(delete(Organization).where(Organization.name.like("Test:%")))
        db.commit()


@pytest.fixture(autouse=True)
def _no_overture_network(monkeypatch):
    """Tests never read Overture online: searches see no nearby places unless a test supplies them."""
    from app import overture

    def blocked(*args):
        raise RuntimeError("Tests don't read Overture online; replace fetch_places / fetch_nearby.")
    monkeypatch.setattr(overture, "_read_area", blocked)
    monkeypatch.setattr(overture, "fetch_nearby", lambda zip_code: [])



@pytest.fixture(autouse=True)
def _no_background_reason_checks(monkeypatch):
    """A free search's background website check never runs in tests (test_billing calls the real one)."""
    from app import search_jobs
    monkeypatch.setattr(search_jobs, "reasons_after_free_search", lambda db, account_id: None)


@pytest.fixture(autouse=True)
def _no_website_reads(monkeypatch):
    """Searches never read real websites in tests unless a test supplies a fake reader."""
    from app import website
    monkeypatch.setattr(website, "read_site", lambda url: ("no_site", "", "", "", ""))
    monkeypatch.setattr(website, "site_status", lambda url: "no_site")


@pytest.fixture(autouse=True)
def _no_background_closed_checks(monkeypatch):
    """The "May be closed" second look (a few minutes after a search) never waits in a background thread in tests."""
    from app import closed
    monkeypatch.setattr(closed, "spawn", lambda fn, *a: None)


@pytest.fixture(autouse=True)
def _no_foursquare_reads(monkeypatch):
    """Foursquare is never read online in tests unless a test supplies fake places."""
    from app import foursquare
    monkeypatch.setattr(foursquare, "fetch_zip", lambda zip_code: None)
    monkeypatch.setattr(foursquare, "warm", lambda zips: None)


@pytest.fixture(autouse=True)
def _no_contact_lookups(monkeypatch):
    """Email domains are never looked up, and older leads' websites never read again, unless a test supplies a fake."""
    from app import contacts
    monkeypatch.setattr(contacts, "takes_mail", lambda domain: None)
    monkeypatch.setattr(contacts, "_read", lambda url: ("error", "", ""))

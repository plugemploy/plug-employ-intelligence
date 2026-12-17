"""confirmed phones, website emails, wrong number / bad email

Revision ID: a4e9c1d7b532
Revises: f2c8a4b6d917
Create Date: 2026-12-17 16:00:00.000000

"""
from types import SimpleNamespace
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4e9c1d7b532'
down_revision: Union[str, Sequence[str], None] = 'f2c8a4b6d917'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TEXTS = [('phone_confirmed', sa.String(20)), ('listing_source', sa.String(100)), ('bad_phones', sa.Text()),
         ('email_source', sa.String(20)), ('bad_emails', sa.Text())]
DATES = ['phone_reported_at', 'email_checked_at', 'email_reported_at', 'contacts_checked_at']
CHANGED = ('phone', 'phone_source', 'phone_confirmed', 'other_phone', 'other_phone_source', 'email', 'email_source')


def upgrade() -> None:
    for name, kind in TEXTS:
        op.add_column('leads', sa.Column(name, kind, server_default='', nullable=False))
    for name in DATES:
        op.add_column('leads', sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column('leads', sa.Column('phone_reported_confirmed', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('accounts', sa.Column('close_confirmed_only', sa.Boolean(), server_default='false', nullable=False))
    op.create_index('ix_leads_phone_confirmed', 'leads', ['phone_confirmed'])
    # Leads whose website was already read: use the saved text (no website visits here; the nightly check reads
    # them again for emails and numbers further down the page).
    from app import contacts, phones
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT id, phone, phone_source, other_phone, other_phone_source, email, website, website_text, status, source, "
        "close_lead_id FROM leads WHERE website_status = 'ok' AND website_text <> ''")).mappings().all()
    for r in rows:
        lead = SimpleNamespace(**{k: v or "" for k, v in r.items()}, phone_confirmed="", email_source="",
                               email_checked_at=None, bad_phones="", bad_emails="")
        before = {c: getattr(lead, c) for c in CHANGED}
        phones.from_site(lead)
        contacts.email_from_site(lead)
        after = {c: getattr(lead, c) for c in CHANGED}
        if after != before:
            conn.execute(sa.text("UPDATE leads SET " + ", ".join(f"{c} = :{c}" for c in CHANGED) + " WHERE id = :id"),
                         dict(after, id=r["id"]))


def downgrade() -> None:
    op.drop_index('ix_leads_phone_confirmed', 'leads')
    op.drop_column('accounts', 'close_confirmed_only')
    for name in ['phone_reported_confirmed', *DATES, *[n for n, _ in TEXTS]]:
        op.drop_column('leads', name)

"""purge_demo_records_for_production

Revision ID: c8f219b49a12
Revises: 99a722c3e681
Create Date: 2026-11-16 15:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c8f219b49a12'
down_revision: Union[str, Sequence[str], None] = '99a722c3e681'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    # Safely clear demo operational records in correct foreign key order
    bind.execute(sa.text("DELETE FROM maintenance_updates;"))
    bind.execute(sa.text("DELETE FROM maintenance_tickets;"))
    bind.execute(sa.text("DELETE FROM asset_movements;"))
    bind.execute(sa.text("DELETE FROM inventory_transactions;"))
    bind.execute(sa.text("DELETE FROM status_history;"))
    bind.execute(sa.text("DELETE FROM attachments;"))
    bind.execute(sa.text("DELETE FROM assets;"))
    bind.execute(sa.text("DELETE FROM notifications;"))
    bind.execute(sa.text("DELETE FROM audit_logs;"))
    # Update organization name to official CMRL
    bind.execute(
        sa.text(
            "UPDATE system_settings SET value = 'Chennai Metro Rail Limited (CMRL) - Nandanam Head Office' "
            "WHERE key = 'organization_name';"
        )
    )


def downgrade() -> None:
    pass

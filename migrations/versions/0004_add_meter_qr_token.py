"""Add a unique QR token to every meter.

Revision ID: 0004_add_meter_qr_token
Revises: 0003_store_ocr_response
Create Date: 2026-12-05
"""

from alembic import op
import sqlalchemy as sa

revision="0004_add_meter_qr_token"
down_revision="0003_store_ocr_response"
branch_labels=None
depends_on=None

def upgrade() -> None:
    op.add_column(
        "meters",
        sa.Column("qr_token",sa.Uuid(),server_default=sa.text("gen_random_uuid()"),nullable=False),
    )
    op.create_unique_constraint("uq_meters_qr_token","meters",["qr_token"])

def downgrade()-> None:
    op.drop_constraint("uq_meters_qr_token","meters",type_="unique")
    op.drop_column("meters","qr_token")

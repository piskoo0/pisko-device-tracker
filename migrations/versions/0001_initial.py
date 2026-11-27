from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("secrets", sa.Column("digest", sa.String(64), primary_key=True),
                    sa.Column("purpose", sa.String(16), nullable=False), sa.Column("expires", sa.Float(), nullable=False))
    op.create_index("ix_secrets_purpose", "secrets", ["purpose"])
    op.create_index("ix_secrets_expires", "secrets", ["expires"])
    op.create_table("devices", sa.Column("id", sa.String(64), primary_key=True),
                    sa.Column("digest", sa.String(64), nullable=False, unique=True),
                    sa.Column("name", sa.String(100), nullable=False),
                    sa.Column("revoked", sa.Boolean(), nullable=False), sa.Column("seen", sa.Float(), nullable=False),
                    sa.Column("latest_fix", sa.JSON()), sa.Column("latest_report", sa.JSON()))
    op.create_table("reports", sa.Column("device", sa.String(64), primary_key=True),
                    sa.Column("id", sa.String(36), primary_key=True),
                    sa.Column("timestamp", sa.Float(), nullable=False), sa.Column("data", sa.JSON(), nullable=False))
    op.create_index("ix_reports_timestamp", "reports", ["timestamp"])
    op.create_table("events", sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("timestamp", sa.Float(), nullable=False), sa.Column("kind", sa.String(64), nullable=False),
                    sa.Column("detail", sa.String(160), nullable=False))
    op.create_index("ix_events_timestamp", "events", ["timestamp"])
    op.create_table("config", sa.Column("key", sa.String(100), primary_key=True),
                    sa.Column("data", sa.JSON(), nullable=False))


def downgrade():
    for table in ("config", "events", "reports", "devices", "secrets"):
        op.drop_table(table)

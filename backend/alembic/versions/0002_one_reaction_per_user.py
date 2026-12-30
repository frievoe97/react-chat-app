"""Keep one reaction per user and message."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NAMING = {"uq": "%(table_name)s_%(column_0_N_name)s_key"}
OLD_CONSTRAINT = "chat_reactions_message_id_user_id_emoji_key"
NEW_CONSTRAINT = "chat_reactions_message_id_user_id_key"


def upgrade():
    reactions = sa.table("chat_reactions", sa.column("id"), sa.column("message_id"), sa.column("user_id"))
    latest = sa.select(sa.func.max(reactions.c.id)).group_by(reactions.c.message_id, reactions.c.user_id)
    op.execute(reactions.delete().where(reactions.c.id.not_in(latest)))
    with op.batch_alter_table("chat_reactions", naming_convention=NAMING) as batch:
        batch.drop_constraint(OLD_CONSTRAINT, type_="unique")
        batch.create_unique_constraint(NEW_CONSTRAINT, ["message_id", "user_id"])


def downgrade():
    with op.batch_alter_table("chat_reactions", naming_convention=NAMING) as batch:
        batch.drop_constraint(NEW_CONSTRAINT, type_="unique")
        batch.create_unique_constraint(OLD_CONSTRAINT, ["message_id", "user_id", "emoji"])

"""add email verification and password reset

Revision ID: e5c1a7d2b904
Revises: 00b9cae11b95
Create Date: 2026-12-02 06:30:00.000000

New accounts must prove they receive mail at the invited address before
they are created (a six-digit code), and people can reset a forgotten
password through a link sent by email.

- users.email_verified_at: when the address was proved (null for accounts
  made before this, or by the terminal command).
- invitations: the current verification code (an HMAC, never the code), its
  expiry, wrong tries and codes sent. The invitation_by_token_hash function
  returns the new columns too: it selects whole rows.
- password_reset_tokens: hashed, single-use, short-lived links. Users are
  not school-owned, so no Row-Level Security (like sessions). sms_app gets
  row access through the default privileges, as for every table.
- login_attempts: two more key types, for rate limiting reset requests.

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e5c1a7d2b904'
down_revision = '00b9cae11b95'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table('invitations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('verification_code_hash', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('verification_expires_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('verification_attempts', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('verification_sends', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('verification_last_sent_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(
            'verification_code_complete',
            '(verification_code_hash IS NULL) = (verification_expires_at IS NULL)',
        )
        batch_op.create_check_constraint(
            'verification_counts_positive',
            'verification_attempts >= 0 AND verification_sends >= 0',
        )

    op.create_table('password_reset_tokens',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint('expires_at > created_at', name=op.f('ck_password_reset_tokens_expires_after_creation')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_password_reset_tokens_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_password_reset_tokens')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_password_reset_tokens_token_hash'))
    )
    with op.batch_alter_table('password_reset_tokens', schema=None) as batch_op:
        batch_op.create_index('ix_password_reset_tokens_user', ['user_id'], unique=False)
        batch_op.create_index('ix_password_reset_tokens_expires', ['expires_at'], unique=False)

    with op.batch_alter_table('login_attempts', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_login_attempts_key_type_valid'), type_='check')
        batch_op.create_check_constraint(
            'key_type_valid',
            "key_type IN ('account', 'ip', 'reset_account', 'reset_ip')",
        )


def downgrade():
    op.execute("DELETE FROM login_attempts WHERE key_type IN ('reset_account', 'reset_ip')")
    with op.batch_alter_table('login_attempts', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_login_attempts_key_type_valid'), type_='check')
        batch_op.create_check_constraint('key_type_valid', "key_type IN ('account', 'ip')")

    with op.batch_alter_table('password_reset_tokens', schema=None) as batch_op:
        batch_op.drop_index('ix_password_reset_tokens_expires')
        batch_op.drop_index('ix_password_reset_tokens_user')
    op.drop_table('password_reset_tokens')

    with op.batch_alter_table('invitations', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_invitations_verification_counts_positive'), type_='check')
        batch_op.drop_constraint(op.f('ck_invitations_verification_code_complete'), type_='check')
        batch_op.drop_column('verification_last_sent_at')
        batch_op.drop_column('verification_sends')
        batch_op.drop_column('verification_attempts')
        batch_op.drop_column('verification_expires_at')
        batch_op.drop_column('verification_code_hash')

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('email_verified_at')

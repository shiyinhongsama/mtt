"""Document parsing versions, blocks and generated candidates.

Revision ID: 0008_agent_documents
Revises: 0007_plan_scopes
"""

from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0008_agent_documents"
down_revision: str | None = "0007_plan_scopes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("agentdocument"):
        op.create_table(
            "agentdocument",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("raw_artifact_id", sa.Integer(), sa.ForeignKey("agentartifact.id"), nullable=False),
            sa.Column("title", sa.String(), nullable=False),
            sa.Column("mime", sa.String(), nullable=False),
            sa.Column("current_version_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_agentdocument_owner_id", "agentdocument", ["owner_id"])
        op.create_index("ix_agentdocument_raw_artifact_id", "agentdocument", ["raw_artifact_id"])
    if not inspector.has_table("agentdocumentversion"):
        op.create_table(
            "agentdocumentversion",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("document_id", sa.Integer(), sa.ForeignKey("agentdocument.id"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("parser_name", sa.String(), nullable=False),
            sa.Column("parser_version", sa.String(), nullable=False),
            sa.Column("status", sa.String(), nullable=False),
            sa.Column("quality_report", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_agentdocumentversion_document_id", "agentdocumentversion", ["document_id"])
    if not inspector.has_table("agentdocumentblock"):
        op.create_table(
            "agentdocumentblock",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("document_version_id", sa.Integer(), sa.ForeignKey("agentdocumentversion.id"), nullable=False),
            sa.Column("ordinal", sa.Integer(), nullable=False),
            sa.Column("kind", sa.String(), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("heading_path", sa.String(), nullable=False),
            sa.Column("locator", sa.String(), nullable=False),
            sa.Column("content_hash", sa.String(), nullable=False),
        )
        op.create_index("uq_agentblock_version_ordinal", "agentdocumentblock",
                        ["document_version_id", "ordinal"], unique=True)
        op.create_index("ix_agentdocumentblock_document_version_id", "agentdocumentblock", ["document_version_id"])
    if not inspector.has_table("agentgenerationcandidate"):
        op.create_table(
            "agentgenerationcandidate",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("run_id", sa.Integer(), sa.ForeignKey("agentrun.id"), nullable=False),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("document_version_id", sa.Integer(), sa.ForeignKey("agentdocumentversion.id"), nullable=False),
            sa.Column("block_id", sa.Integer(), sa.ForeignKey("agentdocumentblock.id"), nullable=False),
            sa.Column("bank_id", sa.Integer(), sa.ForeignKey("questionbank.id"), nullable=True),
            sa.Column("question", sa.Text(), nullable=False),
            sa.Column("evidence_quote", sa.Text(), nullable=False),
            sa.Column("locator", sa.String(), nullable=False),
            sa.Column("dedupe_hash", sa.String(), nullable=False),
            sa.Column("duplicate_reason", sa.String(), nullable=False),
            sa.Column("status", sa.String(), nullable=False),
            sa.Column("accepted_question_id", sa.Integer(), sa.ForeignKey("question.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_agentgenerationcandidate_run_id", "agentgenerationcandidate", ["run_id"])
        op.create_index("ix_agentgenerationcandidate_owner_id", "agentgenerationcandidate", ["owner_id"])
        op.create_index("ix_agentgenerationcandidate_document_version_id", "agentgenerationcandidate", ["document_version_id"])
        op.create_index("ix_agentgenerationcandidate_block_id", "agentgenerationcandidate", ["block_id"])
        op.create_index("ix_agentgenerationcandidate_bank_id", "agentgenerationcandidate", ["bank_id"])
        op.create_index("uq_agentcandidate_run_dedupe", "agentgenerationcandidate", ["run_id", "dedupe_hash"], unique=True)


def downgrade() -> None:
    for table in ("agentgenerationcandidate", "agentdocumentblock", "agentdocumentversion", "agentdocument"):
        op.drop_table(table)

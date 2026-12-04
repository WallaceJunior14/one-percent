"""Esquema inicial do histórico (spec 003).

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("card_id", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
        sa.UniqueConstraint("canonical_url", name=op.f("uq_items_canonical_url")),
        sa.UniqueConstraint("card_id", name=op.f("uq_items_card_id")),
    )
    op.create_table(
        "runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("content_date", sa.Date(), nullable=False),
        sa.Column("pipeline_version", sa.Text(), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("origin_run_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["origin_run_id"], ["runs.id"], name=op.f("fk_runs_origin_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
        sa.UniqueConstraint("external_id", name=op.f("uq_runs_external_id")),
    )
    op.create_index("ix_runs_content_date", "runs", ["content_date"], unique=False)
    op.create_table(
        "days",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("content_date", sa.Date(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Text(), nullable=False),
        sa.Column("contract_hash", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_days_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_days")),
        sa.UniqueConstraint("run_id", name=op.f("uq_days_run_id")),
    )
    op.create_index("ix_days_content_date", "days", ["content_date"], unique=False)
    op.create_index("ix_days_content_hash", "days", ["content_hash"], unique=False)
    op.create_table(
        "item_contents",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=False),
        sa.Column("source_weight", sa.Float(), server_default=sa.text("1"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("area_id", sa.Text(), nullable=False),
        sa.Column("subarea_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column(
            "url", sa.Text(), nullable=False, comment="como a fonte entregou, antes da canonização"
        ),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("authors", sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("venue", sa.Text(), nullable=True),
        sa.Column("is_preprint", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("pdf_url", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind in ('news', 'paper')", name=op.f("ck_item_contents_kind")),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_item_contents_item_id_items")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_item_contents")),
        sa.UniqueConstraint("content_hash", name=op.f("uq_item_contents_content_hash")),
    )
    op.create_index("ix_item_contents_item_id", "item_contents", ["item_id"], unique=False)
    op.create_index(
        "ix_item_contents_published_at", "item_contents", ["published_at"], unique=False
    )
    op.create_table(
        "run_results",
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("collected_count", sa.Integer(), nullable=True),
        sa.Column("in_window_count", sa.Integer(), nullable=True),
        sa.Column("unique_count", sa.Integer(), nullable=True),
        sa.Column("selected_count", sa.Integer(), nullable=True),
        sa.Column("summarized_count", sa.Integer(), nullable=True),
        sa.Column("card_count", sa.Integer(), nullable=True),
        sa.Column("shortened_count", sa.Integer(), nullable=True),
        sa.Column(
            "compared_with_history",
            sa.Boolean(),
            nullable=True,
            comment="nulo = a comparação com dias anteriores não se aplica ou não rodou",
        ),
        sa.Column("input_tokens", sa.BigInteger(), nullable=True),
        sa.Column("output_tokens", sa.BigInteger(), nullable=True),
        sa.Column(
            "cost_usd",
            sa.Numeric(precision=12, scale=6),
            nullable=True,
            comment="nulo = custo desconhecido",
        ),
        sa.Column(
            "alerts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "finished_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status in ('generated', 'not_published', 'skipped', 'failed')",
            name=op.f("ck_run_results_status"),
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_run_results_run_id_runs")),
        sa.PrimaryKeyConstraint("run_id", name=op.f("pk_run_results")),
    )
    op.create_table(
        "source_failures",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.CheckConstraint("attempts >= 1", name=op.f("ck_source_failures_attempts")),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_source_failures_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_failures")),
    )
    op.create_index("ix_source_failures_run_id", "source_failures", ["run_id"], unique=False)
    op.create_index("ix_source_failures_source_id", "source_failures", ["source_id"], unique=False)
    op.create_table(
        "summaries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("raw_response", sa.Text(), nullable=True),
        sa.Column("final_text", sa.Text(), nullable=True),
        sa.Column(
            "errors",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "shortened_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("input_tokens", sa.BigInteger(), nullable=True),
        sa.Column("output_tokens", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_summaries_item_id_items")),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_summaries_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_summaries")),
    )
    op.create_index("ix_summaries_item_id", "summaries", ["item_id"], unique=False)
    op.create_index("ix_summaries_run_id", "summaries", ["run_id"], unique=False)
    op.create_table(
        "observations",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("content_id", sa.BigInteger(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("related_content_id", sa.BigInteger(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("popularity", sa.Integer(), nullable=True),
        sa.Column("coverage", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.CheckConstraint(
            "decision in ('card', 'out_of_window', 'duplicate', 'already_published', 'below_rank', 'over_item_limit', 'no_summary', 'invalid_summary', 'invalid_card')",
            name=op.f("ck_observations_decision"),
        ),
        sa.ForeignKeyConstraint(
            ["content_id"],
            ["item_contents.id"],
            name=op.f("fk_observations_content_id_item_contents"),
        ),
        sa.ForeignKeyConstraint(
            ["related_content_id"],
            ["item_contents.id"],
            name=op.f("fk_observations_related_content_id_item_contents"),
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_observations_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_observations")),
        sa.UniqueConstraint("run_id", "content_id", name=op.f("uq_observations_run_id_content_id")),
    )
    op.create_index("ix_observations_content_id", "observations", ["content_id"], unique=False)
    op.create_index(
        "ix_observations_related_content_id", "observations", ["related_content_id"], unique=False
    )
    op.create_table(
        "publications",
        sa.Column("day_id", sa.BigInteger(), nullable=False),
        sa.Column("confirmed_hash", sa.Text(), nullable=False),
        sa.Column(
            "confirmed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["day_id"], ["days.id"], name=op.f("fk_publications_day_id_days")),
        sa.PrimaryKeyConstraint("day_id", name=op.f("pk_publications")),
    )
    op.create_table(
        "published_cards",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("day_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("summary_id", sa.BigInteger(), nullable=True),
        sa.Column("content_id", sa.BigInteger(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("card_id", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("original_title", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("area_id", sa.Text(), nullable=False),
        sa.Column("subarea_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.CheckConstraint("kind in ('news', 'paper')", name=op.f("ck_published_cards_kind")),
        sa.ForeignKeyConstraint(
            ["content_id"],
            ["item_contents.id"],
            name=op.f("fk_published_cards_content_id_item_contents"),
        ),
        sa.ForeignKeyConstraint(
            ["day_id"], ["days.id"], name=op.f("fk_published_cards_day_id_days")
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_published_cards_item_id_items")
        ),
        sa.ForeignKeyConstraint(
            ["summary_id"], ["summaries.id"], name=op.f("fk_published_cards_summary_id_summaries")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_published_cards")),
        sa.UniqueConstraint("day_id", "item_id", name=op.f("uq_published_cards_day_id_item_id")),
    )
    op.create_index("ix_published_cards_card_id", "published_cards", ["card_id"], unique=False)
    op.create_index(
        "ix_published_cards_content_id", "published_cards", ["content_id"], unique=False
    )
    op.create_index("ix_published_cards_item_id", "published_cards", ["item_id"], unique=False)
    op.create_index(
        "ix_published_cards_search",
        "published_cards",
        [sa.text("to_tsvector('portuguese'::regconfig, (title || ' '::text) || summary)")],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_published_cards_summary_id", "published_cards", ["summary_id"], unique=False
    )
    op.create_index("ix_published_cards_url", "published_cards", ["url"], unique=False)
    op.create_table(
        "card_reviews",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("published_card_id", sa.BigInteger(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "reviewed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "verdict in ('accurate', 'inaccurate')", name=op.f("ck_card_reviews_verdict")
        ),
        sa.ForeignKeyConstraint(
            ["published_card_id"],
            ["published_cards.id"],
            name=op.f("fk_card_reviews_published_card_id_published_cards"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_card_reviews")),
    )
    op.create_index(
        "ix_card_reviews_published_card_id", "card_reviews", ["published_card_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_card_reviews_published_card_id", table_name="card_reviews")
    op.drop_table("card_reviews")
    op.drop_index("ix_published_cards_url", table_name="published_cards")
    op.drop_index("ix_published_cards_summary_id", table_name="published_cards")
    op.drop_index("ix_published_cards_search", table_name="published_cards", postgresql_using="gin")
    op.drop_index("ix_published_cards_item_id", table_name="published_cards")
    op.drop_index("ix_published_cards_content_id", table_name="published_cards")
    op.drop_index("ix_published_cards_card_id", table_name="published_cards")
    op.drop_table("published_cards")
    op.drop_table("publications")
    op.drop_index("ix_observations_related_content_id", table_name="observations")
    op.drop_index("ix_observations_content_id", table_name="observations")
    op.drop_table("observations")
    op.drop_index("ix_summaries_run_id", table_name="summaries")
    op.drop_index("ix_summaries_item_id", table_name="summaries")
    op.drop_table("summaries")
    op.drop_index("ix_source_failures_source_id", table_name="source_failures")
    op.drop_index("ix_source_failures_run_id", table_name="source_failures")
    op.drop_table("source_failures")
    op.drop_table("run_results")
    op.drop_index("ix_item_contents_published_at", table_name="item_contents")
    op.drop_index("ix_item_contents_item_id", table_name="item_contents")
    op.drop_table("item_contents")
    op.drop_index("ix_days_content_hash", table_name="days")
    op.drop_index("ix_days_content_date", table_name="days")
    op.drop_table("days")
    op.drop_index("ix_runs_content_date", table_name="runs")
    op.drop_table("runs")
    op.drop_table("items")

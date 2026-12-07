"""Tabelas do histórico (SQLAlchemy Core). A fonte do esquema é este arquivo: as migrações em
`migrations/versions` o reproduzem, e um teste confere que os dois não divergem.

O conteúdo do dia fica como texto (`days.content`), byte a byte como foi publicado, para que
o hash gravado continue valendo.
"""

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

RUN_STATUSES = ("generated", "not_published", "skipped", "failed")
DECISIONS = (
    "card",
    "out_of_window",
    "duplicate",
    "already_published",
    "below_rank",
    "over_item_limit",
    "no_summary",
    "invalid_summary",
    "invalid_card",
)
REVIEW_VERDICTS = ("accurate", "inaccurate")
CARD_KINDS = ("news", "paper")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} in ({', '.join(repr(value) for value in values)})"


metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


def _id() -> Column[int]:
    return Column("id", BigInteger, Identity(always=True), primary_key=True)


runs = Table(
    "runs",
    metadata,
    _id(),
    Column("external_id", Text, nullable=False),
    Column("trigger", Text, nullable=False),
    Column("content_date", Date, nullable=False),
    Column("pipeline_version", Text, nullable=False),
    Column("params", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("origin_run_id", BigInteger, ForeignKey("runs.id"), nullable=True),
    Column("started_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint("external_id"),
    Index("ix_runs_content_date", "content_date"),
)

run_results = Table(
    "run_results",
    metadata,
    Column("run_id", BigInteger, ForeignKey("runs.id"), primary_key=True),
    Column("status", Text, nullable=False),
    Column("reason", Text),
    Column("collected_count", Integer),
    Column("in_window_count", Integer),
    Column("unique_count", Integer),
    Column("selected_count", Integer),
    Column("summarized_count", Integer),
    Column("card_count", Integer),
    Column("shortened_count", Integer),
    Column(
        "compared_with_history",
        Boolean,
        comment="nulo = a comparação com dias anteriores não se aplica ou não rodou",
    ),
    Column("input_tokens", BigInteger),
    Column("output_tokens", BigInteger),
    Column("cost_usd", Numeric(12, 6), comment="nulo = custo desconhecido"),
    Column("alerts", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("finished_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint(_in("status", RUN_STATUSES), name="status"),
)

source_failures = Table(
    "source_failures",
    metadata,
    _id(),
    Column("run_id", BigInteger, ForeignKey("runs.id"), nullable=False),
    Column("source_id", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("attempts", Integer, nullable=False),
    CheckConstraint("attempts >= 1", name="attempts"),
    Index("ix_source_failures_run_id", "run_id"),
    Index("ix_source_failures_source_id", "source_id"),
)

items = Table(
    "items",
    metadata,
    _id(),
    Column("card_id", Text, nullable=False),
    Column("canonical_url", Text, nullable=False),
    UniqueConstraint("card_id"),
    UniqueConstraint("canonical_url"),
)

item_contents = Table(
    "item_contents",
    metadata,
    _id(),
    Column("item_id", BigInteger, ForeignKey("items.id"), nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("source_id", Text, nullable=False),
    Column("source_name", Text, nullable=False),
    Column("source_weight", Float, nullable=False, server_default=text("1")),
    Column("kind", Text, nullable=False),
    Column("area_id", Text, nullable=False),
    Column("subarea_id", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("url", Text, nullable=False, comment="como a fonte entregou, antes da canonização"),
    Column("summary", Text, nullable=False),
    Column("authors", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    Column("venue", Text),
    Column("is_preprint", Boolean, nullable=False, server_default=text("false")),
    Column("pdf_url", Text),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("first_seen_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint("content_hash"),
    CheckConstraint("kind in ('news', 'paper')", name="kind"),
    Index("ix_item_contents_item_id", "item_id"),
    Index("ix_item_contents_published_at", "published_at"),
)

observations = Table(
    "observations",
    metadata,
    _id(),
    Column("run_id", BigInteger, ForeignKey("runs.id"), nullable=False),
    Column("content_id", BigInteger, ForeignKey("item_contents.id"), nullable=False),
    Column("decision", Text, nullable=False),
    Column("related_content_id", BigInteger, ForeignKey("item_contents.id")),
    Column("position", Integer),
    Column("score", Float),
    Column("popularity", Integer),
    Column("coverage", Integer, nullable=False, server_default=text("1")),
    Column(
        "previous_date",
        Date,
        comment="para already_published: o dia do card anterior que casou com o item",
    ),
    UniqueConstraint("run_id", "content_id"),
    CheckConstraint(_in("decision", DECISIONS), name="decision"),
    Index("ix_observations_content_id", "content_id"),
    Index("ix_observations_related_content_id", "related_content_id"),
)

summaries = Table(
    "summaries",
    metadata,
    _id(),
    Column("run_id", BigInteger, ForeignKey("runs.id"), nullable=False),
    Column("item_id", BigInteger, ForeignKey("items.id"), nullable=False),
    Column("model", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    Column("raw_response", Text),
    Column("final_text", Text),
    Column("errors", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("shortened_fields", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("input_tokens", BigInteger),
    Column("output_tokens", BigInteger),
    Index("ix_summaries_run_id", "run_id"),
    Index("ix_summaries_item_id", "item_id"),
)

days = Table(
    "days",
    metadata,
    _id(),
    Column("run_id", BigInteger, ForeignKey("runs.id"), nullable=False),
    Column("content_date", Date, nullable=False),
    Column("content", Text, nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("schema_version", Text, nullable=False),
    Column("contract_hash", Text, nullable=False),
    UniqueConstraint("run_id"),
    Index("ix_days_content_date", "content_date"),
    Index("ix_days_content_hash", "content_hash"),
)

published_cards = Table(
    "published_cards",
    metadata,
    _id(),
    Column("day_id", BigInteger, ForeignKey("days.id"), nullable=False),
    Column("item_id", BigInteger, ForeignKey("items.id"), nullable=False),
    # Dias importados do site não têm resumo nem item coletado guardados.
    Column("summary_id", BigInteger, ForeignKey("summaries.id")),
    Column("content_id", BigInteger, ForeignKey("item_contents.id")),
    Column("position", Integer, nullable=False),
    # Cópia dos campos que a busca e a comparação entre dias usam, para não depender dos
    # dados brutos, que vencem.
    Column("card_id", Text, nullable=False),
    Column("url", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("original_title", Text),
    Column("summary", Text, nullable=False),
    Column("area_id", Text, nullable=False),
    Column("subarea_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    UniqueConstraint("day_id", "item_id"),
    CheckConstraint(_in("kind", CARD_KINDS), name="kind"),
    Index("ix_published_cards_item_id", "item_id"),
    Index("ix_published_cards_summary_id", "summary_id"),
    Index("ix_published_cards_content_id", "content_id"),
    Index("ix_published_cards_card_id", "card_id"),
    Index("ix_published_cards_url", "url"),
    # Índice sobre a expressão: guardar o vetor na tabela triplicaria o tamanho dela.
    Index(
        "ix_published_cards_search",
        text("to_tsvector('portuguese'::regconfig, (title || ' '::text) || summary)"),
        postgresql_using="gin",
    ),
)

publications = Table(
    "publications",
    metadata,
    Column("day_id", BigInteger, ForeignKey("days.id"), primary_key=True),
    Column("confirmed_hash", Text, nullable=False),
    Column("confirmed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

card_reviews = Table(
    "card_reviews",
    metadata,
    _id(),
    Column("published_card_id", BigInteger, ForeignKey("published_cards.id"), nullable=False),
    Column("verdict", Text, nullable=False),
    Column("notes", Text),
    Column("reviewed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint(_in("verdict", REVIEW_VERDICTS), name="verdict"),
    Index("ix_card_reviews_published_card_id", "published_card_id"),
)

"""Retenção dos dados brutos (`purge_expired`) e data do card anterior em `observations`.

Revision ID: 0003
Revises: 0002

Duas mudanças aditivas: a versão anterior do código (revisão 0002) continua funcionando até esta
migração ser aplicada, e depois dela também.

`purge_expired` roda como o dono (SECURITY DEFINER) e só o dono pode executá-la: quem insere, o
escritor do workflow diário, não ganha o poder de apagar (RNF-210). A função recusa prazos
menores que 30 dias e só remove dado bruto vencido que nenhum card publicado usa.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PURGE_EXPIRED = """
CREATE FUNCTION purge_expired(retention_days integer)
RETURNS TABLE (deleted_observations bigint, deleted_summaries bigint, deleted_contents bigint)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $body$
DECLARE
    cutoff timestamptz;
BEGIN
    IF retention_days IS NULL OR retention_days < 30 THEN
        RAISE EXCEPTION 'o prazo de retenção mínimo é de 30 dias (recebido: %)', retention_days
            USING ERRCODE = '22023';
    END IF;
    cutoff := now() - retention_days * interval '1 day';

    -- Observações de execuções vencidas, exceto as do conteúdo de card publicado.
    DELETE FROM observations o
    USING runs r
    WHERE r.id = o.run_id
      AND r.started_at < cutoff
      AND NOT EXISTS (SELECT 1 FROM published_cards p WHERE p.content_id = o.content_id);
    GET DIAGNOSTICS deleted_observations = ROW_COUNT;

    DELETE FROM summaries s
    USING runs r
    WHERE r.id = s.run_id
      AND r.started_at < cutoff
      AND NOT EXISTS (SELECT 1 FROM published_cards p WHERE p.summary_id = s.id);
    GET DIAGNOSTICS deleted_summaries = ROW_COUNT;

    -- Conteúdo vencido que nenhum card publicado nem observação restante referencia.
    DELETE FROM item_contents c
    WHERE c.first_seen_at < cutoff
      AND NOT EXISTS (SELECT 1 FROM published_cards p WHERE p.content_id = c.id)
      AND NOT EXISTS (
          SELECT 1 FROM observations o WHERE o.content_id = c.id OR o.related_content_id = c.id
      );
    GET DIAGNOSTICS deleted_contents = ROW_COUNT;

    RETURN NEXT;
END
$body$
"""


def upgrade() -> None:
    op.add_column(
        "observations",
        sa.Column(
            "previous_date",
            sa.Date(),
            nullable=True,
            comment="para already_published: o dia do card anterior que casou com o item",
        ),
    )
    op.execute(PURGE_EXPIRED)
    op.execute("REVOKE ALL ON FUNCTION purge_expired(integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION purge_expired(integer) TO history_owner")


def downgrade() -> None:
    op.execute("DROP FUNCTION purge_expired(integer)")
    op.drop_column("observations", "previous_date")

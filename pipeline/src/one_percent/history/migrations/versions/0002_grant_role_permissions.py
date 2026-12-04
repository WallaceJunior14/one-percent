"""Permissões mínimas por função (RNF-210): o escritor lê e insere; o leitor só lê.

As funções são criadas por `roles.sql`, antes da primeira migração. Esta migração roda como
`history_owner`, dono das tabelas, e por isso consegue conceder os privilégios.
"""

from collections.abc import Sequence

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO history_reader, history_writer")
    op.execute("GRANT INSERT ON ALL TABLES IN SCHEMA public TO history_writer")
    # O controle de versão do Alembic é só do dono.
    op.execute("REVOKE INSERT ON alembic_version FROM history_writer")
    # Tabelas criadas por migrações futuras já nascem com as mesmas permissões.
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE history_owner IN SCHEMA public "
        "GRANT SELECT ON TABLES TO history_reader, history_writer"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE history_owner IN SCHEMA public "
        "GRANT INSERT ON TABLES TO history_writer"
    )


def downgrade() -> None:
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE history_owner IN SCHEMA public "
        "REVOKE INSERT ON TABLES FROM history_writer"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE history_owner IN SCHEMA public "
        "REVOKE SELECT ON TABLES FROM history_reader, history_writer"
    )
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM history_reader, history_writer")

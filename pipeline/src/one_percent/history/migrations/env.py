"""Ambiente do Alembic. Usa a conexão entregue por `one_percent.history.migrate` ou, pela linha
de comando (`alembic upgrade head`), o endereço de `HISTORY_DATABASE_URL`, que nunca é impresso.
"""

import os

from alembic import context

from one_percent.history.database import create_history_engine
from one_percent.history.schema import metadata

config = context.config


def _run(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()


connection = config.attributes.get("connection")
if connection is not None:
    _run(connection)
else:
    engine = create_history_engine(os.environ["HISTORY_DATABASE_URL"])
    with engine.connect() as owned_connection:
        _run(owned_connection)
        owned_connection.commit()
    engine.dispose()

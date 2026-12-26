# SPDX-License-Identifier: AGPL-3.0-only

from alembic import context

context.configure(connection=context.config.attributes["connection"])
with context.begin_transaction():
    context.run_migrations()

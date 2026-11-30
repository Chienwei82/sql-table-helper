"""PostgreSQL provider: the PostgreSQL dialect + a psycopg-backed metadata read path."""

from .connection import build_connection_kwargs
from .dialect import PostgresDialect
from .provider import PostgresConnection, PostgresProvider

__all__ = [
    "PostgresConnection",
    "PostgresDialect",
    "PostgresProvider",
    "build_connection_kwargs",
]

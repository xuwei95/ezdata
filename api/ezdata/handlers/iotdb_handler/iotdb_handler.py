"""Apache IoTDB handler: 2.x table model via the official Python client.

Queries use table-model SQL. Writes target an existing table: the handler reads
the table schema, validates the incoming columns, and emits batched multi-row
INSERT statements. A session pool is used because cached handler instances are
shared across threads.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from datetime import time as dt_time
from decimal import Decimal
from itertools import islice
from typing import Any

import pandas as pd

from ezdata.handlers.base import Capability, Column, Connector, ConnectResult
from ezdata.handlers.iotdb_handler.connection_args import connection_args, connection_args_example

_TIMESTAMP_UNITS = ('s', 'ms', 'us', 'ns')
_SELECT_RE = re.compile(r'^\s*(?:select|with)\b', re.IGNORECASE)


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _quote_table(table: str) -> str:
    return '.'.join(_quote_ident(part) for part in str(table).split('.'))


def _quote_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _native_scalar(value: Any) -> Any:
    module = type(value).__module__
    if module.startswith('numpy') and hasattr(value, 'item'):
        try:
            return value.item()
        except (TypeError, ValueError):
            return value
    return value


def _is_null(value: Any) -> bool:
    return value is None or value is pd.NA or value is pd.NaT


def _timestamp_literal(value: Any, unit: str, column_name: str) -> str:
    if isinstance(value, str):
        return _quote_string(value)
    if isinstance(value, (datetime, pd.Timestamp)):
        return _quote_string(value.isoformat(sep=' '))
    if isinstance(value, date):
        return _quote_string(value.isoformat())
    if isinstance(value, bool):
        raise ValueError(f'{column_name}: boolean is not a timestamp')
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f'{column_name}: non-finite timestamp {value!r}')
        try:
            timestamp = pd.Timestamp(value, unit=unit, tz='UTC')
        except (TypeError, ValueError, OverflowError) as e:
            raise ValueError(f'{column_name}: invalid timestamp {value!r} for unit {unit!r}') from e
        return _quote_string(timestamp.isoformat(sep=' '))
    raise ValueError(f'{column_name}: unsupported timestamp value {value!r}')


def _date_literal(value: Any, column_name: str) -> str:
    if isinstance(value, datetime):
        return _quote_string(value.date().isoformat())
    if isinstance(value, date):
        return _quote_string(value.isoformat())
    if isinstance(value, str):
        return _quote_string(value)
    if isinstance(value, bool):
        raise ValueError(f'{column_name}: boolean is not a date')
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f'{column_name}: non-finite date value {value!r}')
        return str(value)
    raise ValueError(f'{column_name}: unsupported date value {value!r}')


def _general_literal(value: Any, column_name: str) -> str:
    if isinstance(value, bool):
        return 'TRUE' if value else 'FALSE'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "'NaN'"
        if math.isinf(value):
            raise ValueError(f'{column_name}: IoTDB does not support non-finite value {value!r}')
        return repr(value)
    if isinstance(value, Decimal):
        if value.is_nan():
            return "'NaN'"
        if not value.is_finite():
            raise ValueError(f'{column_name}: IoTDB does not support non-finite value {value!r}')
        return str(value)
    if isinstance(value, str):
        return _quote_string(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "X'" + bytes(value).hex().upper() + "'"
    if isinstance(value, (dict, list, tuple, set)):
        return _quote_string(json.dumps(value, ensure_ascii=False, default=str))
    if isinstance(value, datetime):
        return _quote_string(value.isoformat(sep=' '))
    if isinstance(value, date):
        return _quote_string(value.isoformat())
    if isinstance(value, dt_time):
        return _quote_string(value.isoformat())
    return _quote_string(str(value))


def _literal(value: Any, column: dict[str, str], timestamp_unit: str) -> str:
    value = _native_scalar(value)
    if _is_null(value):
        return 'NULL'
    column_type = (column.get('type') or '').upper()
    category = (column.get('category') or '').upper()
    column_name = column.get('name') or ''
    if category == 'TIME' or column_type == 'TIMESTAMP':
        return _timestamp_literal(value, timestamp_unit, column_name)
    if column_type == 'DATE':
        return _date_literal(value, column_name)
    return _general_literal(value, column_name)


@dataclass
class _Schema:
    columns: dict[str, dict[str, str]]
    lower_columns: dict[str, list[str]]
    order: list[str]
    time_column: str
    field_columns: set[str]


class IoTDBHandler(Connector):
    name = 'iotdb'
    title = 'Apache IoTDB'
    family = 'timeseries'
    capabilities = Capability.READ | Capability.WRITE | Capability.EXTRACT | Capability.SCHEMA
    write_modes = ('append',)
    connection_args = connection_args
    connection_args_example = connection_args_example
    write_batch_size = 500

    def __init__(self, connection_data: dict[str, Any]) -> None:
        super().__init__(connection_data)
        self._pool = None

    # ---------- client / lifecycle ----------
    @property
    def pool(self) -> Any:
        def _make() -> Any:
            host = str(self.arg('host', default='127.0.0.1') or '127.0.0.1')
            if ':' in host and not host.startswith('['):
                host = f'[{host}]'
            port = int(self.arg('port', default=6667) or 6667)
            database = self.arg('database')
            if not database:
                raise ValueError('IoTDB handler requires a database')

            from iotdb.Session import Session
            from iotdb.table_session_pool import TableSessionPool, TableSessionPoolConfig

            # Resolve the client default explicitly: Session.DEFAULT_ZONE_ID is
            # derived from the host local time zone when the client is imported.
            time_zone = self.arg('time_zone') or Session.DEFAULT_ZONE_ID
            config_kwargs: dict[str, Any] = {
                'node_urls': [f'{host}:{port}'],
                'username': self.arg('user', 'username', default='root'),
                'password': self.arg('password', default='root'),
                'database': database,
                'enable_redirection': True,
                'time_zone': str(time_zone),
            }
            return TableSessionPool(TableSessionPoolConfig(**config_kwargs))

        return self._lazy('_pool', _make)

    def close(self) -> None:
        pool = getattr(self, '_pool', None)
        if pool is not None:
            try:
                pool.close()
            except Exception:
                pass
            self._pool = None
        super().close()

    @contextmanager
    def _session(self) -> Iterator[Any]:
        session = self.pool.get_session()
        try:
            yield session
        finally:
            session.close()

    # ---------- result helpers ----------
    @staticmethod
    def _field_value(field: Any) -> Any:
        if field.is_null():
            return None
        return _native_scalar(field.get_object_value(field.get_data_type()))

    def _iter_rows(self, sql: str) -> Iterator[dict[str, Any]]:
        with self._session() as session:
            with session.execute_query_statement(sql) as data_set:
                names = list(data_set.get_column_names())
                while data_set.has_next():
                    record = data_set.next()
                    yield {
                        name: self._field_value(field) for name, field in zip(names, record.get_fields(), strict=False)
                    }

    def _rows(self, sql: str) -> list[dict[str, Any]]:
        return list(self._iter_rows(sql))

    # ---------- metadata ----------
    def test_connection(self) -> ConnectResult:
        start = time.perf_counter()
        try:
            with self._session() as session:
                with session.execute_query_statement('SHOW TABLES'):
                    pass
            return ConnectResult(True, 'ok', (time.perf_counter() - start) * 1000)
        except Exception as e:
            return ConnectResult(False, str(e))

    def list_tables(self) -> list[str]:
        tables: list[str] = []
        for row in self._iter_rows('SHOW TABLES'):
            values = list(row.values())
            if values and values[0] is not None:
                tables.append(str(values[0]))
        return tables

    def _table_schema(self, table: str) -> list[dict[str, str]]:
        schema: list[dict[str, str]] = []
        for row in self._rows(f'DESC {_quote_table(table)}'):
            values = list(row.values())
            if len(values) < 3:
                continue
            schema.append(
                {
                    'name': str(values[0]),
                    'type': str(values[1] or ''),
                    'category': str(values[2] or '').upper(),
                }
            )
        return schema

    def get_columns(self, table: str) -> list[Column]:
        return [
            Column(name=col['name'], type=col['type'], nullable=True, comment=col['category'])
            for col in self._table_schema(table)
        ]

    # ---------- read path ----------
    def sample_query(self, table: str, limit: int = 100) -> str:
        return f'SELECT * FROM {_quote_table(table)} LIMIT {int(limit)}'

    @staticmethod
    def _with_limit(statement: str, limit: int | None) -> str:
        if not isinstance(statement, str):
            raise ValueError('IoTDB queries must be SQL strings')
        if limit is not None and int(limit) < 0:
            raise ValueError('limit must be non-negative')
        sql = statement.strip().rstrip(';').rstrip()
        if limit is not None and _SELECT_RE.match(sql):
            # Wrap rather than scan for a LIMIT keyword. This keeps the cap in
            # force when LIMIT appears inside a string, in a subquery, or with
            # a larger value than the caller allows.
            sql = f'SELECT * FROM ({sql}) AS _ezdata_query LIMIT {int(limit)}'
        return sql

    def query(self, statement: str, params: dict | None = None, limit: int | None = None) -> list[dict]:
        if params:
            raise ValueError('IoTDB queries do not support bound parameters; inline values into the SQL string')
        sql = self._with_limit(statement, limit)
        if limit is None:
            return self._rows(sql)
        return list(islice(self._iter_rows(sql), int(limit)))

    def extract(self, table: str, **kwargs: Any) -> Any:
        import dlt

        handler = self
        table_name = str(table)

        @dlt.resource(name=table_name, write_disposition='append')
        def _table_rows() -> Iterator[dict[str, Any]]:
            yield from handler._iter_rows(f'SELECT * FROM {_quote_table(table_name)}')

        return _table_rows

    # ---------- write path ----------
    @staticmethod
    def _build_schema(rows: list[dict[str, str]], table: str) -> _Schema:
        if not rows:
            raise ValueError(f'IoTDB table has no columns: {table}')
        columns = {row['name']: row for row in rows}
        lower_columns: dict[str, list[str]] = {}
        for row in rows:
            lower_columns.setdefault(row['name'].lower(), []).append(row['name'])
        time_columns = [row['name'] for row in rows if row['category'] == 'TIME']
        if len(time_columns) != 1:
            raise ValueError(f'IoTDB table {table} must have exactly one TIME column, found {time_columns}')
        field_columns = {row['name'] for row in rows if row['category'] == 'FIELD'}
        if not field_columns:
            raise ValueError(f'IoTDB table {table} has no FIELD column')
        return _Schema(
            columns=columns,
            lower_columns=lower_columns,
            order=[row['name'] for row in rows],
            time_column=time_columns[0],
            field_columns=field_columns,
        )

    @staticmethod
    def _normalize_row(row: Any, index: int, schema: _Schema) -> dict[str, Any]:
        if not isinstance(row, dict):
            raise ValueError(f'record {index}: expected a dict, got {type(row).__name__}')
        resolved: dict[str, Any] = {}
        unknown: list[str] = []
        for raw_key, value in row.items():
            key = raw_key if isinstance(raw_key, str) else str(raw_key)
            if key in schema.columns:
                name = key
            else:
                matches = schema.lower_columns.get(key.lower(), [])
                if len(matches) == 1:
                    name = matches[0]
                elif len(matches) > 1:
                    raise ValueError(f'record {index}: ambiguous column {key!r}')
                else:
                    unknown.append(key)
                    continue
            if name in resolved:
                raise ValueError(f'record {index}: duplicate column {name!r}')
            resolved[name] = value
        if unknown:
            raise ValueError(f'record {index}: unknown columns {unknown}')
        if schema.time_column not in resolved:
            raise ValueError(f'record {index}: missing time column {schema.time_column!r}')
        if _is_null(resolved[schema.time_column]):
            raise ValueError(f'record {index}: time column {schema.time_column!r} must not be null')
        return resolved

    def _write_batch(
        self,
        batch: list[Any],
        table: str,
        schema: _Schema,
        timestamp_unit: str,
        offset: int,
    ) -> int:
        resolved_rows = [self._normalize_row(row, offset + i, schema) for i, row in enumerate(batch)]
        used = {name for row in resolved_rows for name in row}
        ordered = [name for name in schema.order if name in used]
        if not any(name in schema.field_columns for name in ordered):
            raise ValueError(
                f'batch starting at record {offset} has no FIELD column; '
                'IoTDB table model requires at least one FIELD column'
            )
        column_sql = ', '.join(_quote_ident(name) for name in ordered)
        values_sql = ', '.join(
            '(' + ', '.join(_literal(row.get(name), schema.columns[name], timestamp_unit) for name in ordered) + ')'
            for row in resolved_rows
        )
        sql = f'INSERT INTO {_quote_table(table)} ({column_sql}) VALUES {values_sql}'
        with self._session() as session:
            session.execute_non_query_statement(sql)
        return len(resolved_rows)

    def write(
        self,
        data: Iterable[dict] | Any,
        table: str,
        mode: str = 'append',
        **kwargs: Any,
    ) -> Any:
        self.check_write_mode(mode)
        if data is None:
            return {'written': 0}
        if not table:
            raise ValueError('IoTDB target table is required')
        timestamp_unit = str(self.arg('timestamp_unit', default='ms') or 'ms').lower()
        if timestamp_unit not in _TIMESTAMP_UNITS:
            raise ValueError(f'unsupported timestamp_unit {timestamp_unit!r}; expected one of {_TIMESTAMP_UNITS}')

        iterator = iter([data]) if isinstance(data, dict) else iter(data)
        schema: _Schema | None = None
        written = 0
        while True:
            batch = list(islice(iterator, self.write_batch_size))
            if not batch:
                break
            if schema is None:
                schema = self._build_schema(self._table_schema(table), table)
            written += self._write_batch(batch, table, schema, timestamp_unit, written)
        return {'written': written}

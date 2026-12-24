"""Offline tests for the Apache IoTDB handler.

The fake session/pool mirrors the small part of the official client that the
handler uses, so these tests do not need a running IoTDB server.
"""

import os
import sys
import types
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from ezdata.handlers.iotdb_handler.iotdb_handler import IoTDBHandler

COLUMN_NAMES = ['ColumnName', 'DataType', 'Category']
SCHEMA_ROWS = [
    ['time', 'TIMESTAMP', 'TIME'],
    ['site', 'STRING', 'TAG'],
    ['device_id', 'STRING', 'TAG'],
    ['model', 'STRING', 'ATTRIBUTE'],
    ['temperature', 'DOUBLE', 'FIELD'],
    ['active', 'BOOLEAN', 'FIELD'],
    ['note', 'STRING', 'FIELD'],
    ['created_at', 'TIMESTAMP', 'FIELD'],
    ['day', 'DATE', 'FIELD'],
    ['payload', 'BLOB', 'FIELD'],
]


class FakeField:
    def __init__(self, value):
        self._value = value

    def is_null(self):
        return self._value is None

    def get_data_type(self):
        return None

    def get_object_value(self, data_type):
        return self._value


class FakeRecord:
    def __init__(self, values):
        self._fields = [FakeField(value) for value in values]

    def get_fields(self):
        return self._fields


class FakeDataSet:
    def __init__(self, names, rows):
        self._names = list(names)
        self._rows = [FakeRecord(row) for row in rows]
        self._position = -1

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get_column_names(self):
        return list(self._names)

    def has_next(self):
        self._position += 1
        return self._position < len(self._rows)

    def next(self):
        return self._rows[self._position]


class FakeSession:
    def __init__(self, query_results=None):
        self.query_results = list(query_results or [])
        self.queries = []
        self.statements = []
        self.closed = 0
        self.query_error = None

    def execute_query_statement(self, sql):
        self.queries.append(sql)
        if self.query_error is not None:
            raise self.query_error
        if not self.query_results:
            raise AssertionError(f'unexpected query: {sql}')
        names, rows = self.query_results.pop(0)
        return FakeDataSet(names, rows)

    def execute_non_query_statement(self, sql):
        self.statements.append(sql)

    def close(self):
        self.closed += 1


class FakePool:
    def __init__(self, session):
        self.session = session
        self.borrowed = 0
        self.closed = False

    def get_session(self):
        self.borrowed += 1
        return self.session

    def close(self):
        self.closed = True


def make_handler(query_results=None, **config):
    session = FakeSession(query_results)
    pool = FakePool(session)
    handler = IoTDBHandler(
        {
            'host': '127.0.0.1',
            'port': 6667,
            'user': 'root',
            'password': 'root',
            'database': 'iotdb',
            **config,
        }
    )
    handler._pool = pool
    return handler, session, pool


def test_connection_schema_and_discovery():
    schema = IoTDBHandler.connection_schema()
    assert set(schema['required']) == {'host', 'port', 'user', 'password', 'database'}
    assert schema['properties']['timestamp_unit']['default'] == 'ms'
    assert schema['properties']['time_zone']['type'] == 'string'

    from ezdata.handlers import get_write_modes, list_source_types

    source = next(item for item in list_source_types() if item['source_type'] == 'iotdb')
    assert source['title'] == 'Apache IoTDB'
    assert set(source['capabilities']) == {'READ', 'WRITE', 'EXTRACT', 'SCHEMA'}
    assert get_write_modes('iotdb') == ['append']


def test_connection_success():
    handler, session, pool = make_handler([([], [])])
    result = handler.test_connection()
    assert result.success
    assert result.message == 'ok'
    assert session.queries == ['SHOW TABLES']
    assert session.closed == 1


def test_connection_failure():
    handler, session, pool = make_handler()
    session.query_error = RuntimeError('connection refused')
    result = handler.test_connection()
    assert not result.success
    assert 'connection refused' in result.message
    assert session.closed == 1


def test_connection_requires_database():
    handler = IoTDBHandler({'host': '127.0.0.1', 'port': 6667, 'user': 'root', 'password': 'root'})
    result = handler.test_connection()
    assert not result.success
    assert 'database' in result.message


def test_pool_passes_resolved_default_time_zone(monkeypatch):
    class FakeSession:
        DEFAULT_ZONE_ID = 'Asia/Shanghai'

    class FakePoolConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakePool:
        def __init__(self, config):
            self.config = config

    session_module = types.ModuleType('iotdb.Session')
    session_module.Session = FakeSession
    pool_module = types.ModuleType('iotdb.table_session_pool')
    pool_module.TableSessionPool = FakePool
    pool_module.TableSessionPoolConfig = FakePoolConfig
    package = types.ModuleType('iotdb')
    package.__path__ = []
    package.Session = session_module
    package.table_session_pool = pool_module
    monkeypatch.setitem(sys.modules, 'iotdb', package)
    monkeypatch.setitem(sys.modules, 'iotdb.Session', session_module)
    monkeypatch.setitem(sys.modules, 'iotdb.table_session_pool', pool_module)

    base = {'host': '127.0.0.1', 'port': 6667, 'user': 'root', 'password': 'root', 'database': 'iotdb'}
    assert IoTDBHandler(base).pool.config.kwargs['time_zone'] == 'Asia/Shanghai'
    assert IoTDBHandler({**base, 'time_zone': 'UTC'}).pool.config.kwargs['time_zone'] == 'UTC'


def test_list_tables():
    handler, session, pool = make_handler([(['TableName', 'TTL(ms)'], [['weather', 'INF'], ['sensor', 'INF']])])
    assert handler.list_tables() == ['weather', 'sensor']
    assert session.queries == ['SHOW TABLES']


def test_get_columns_reports_table_metadata():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    columns = handler.get_columns('sensor_data')
    assert [(column.name, column.type, column.comment) for column in columns] == [
        ('time', 'TIMESTAMP', 'TIME'),
        ('site', 'STRING', 'TAG'),
        ('device_id', 'STRING', 'TAG'),
        ('model', 'STRING', 'ATTRIBUTE'),
        ('temperature', 'DOUBLE', 'FIELD'),
        ('active', 'BOOLEAN', 'FIELD'),
        ('note', 'STRING', 'FIELD'),
        ('created_at', 'TIMESTAMP', 'FIELD'),
        ('day', 'DATE', 'FIELD'),
        ('payload', 'BLOB', 'FIELD'),
    ]
    assert session.queries == ['DESC "sensor_data"']


def test_query_prompt_uses_sql_and_table_schema():
    from ezdata.services import prompts

    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    prompt = prompts.build_query_prompt(handler, ['sensor_data'], 'show recent temperature values')
    assert 'sensor_data' in prompt
    assert 'temperature DOUBLE' in prompt
    assert 'SELECT' in prompt


def test_query_wraps_select_with_limit():
    handler, session, pool = make_handler([(['time', 'site'], [['2025-11-26 10:00:00', None]])])
    rows = handler.query('SELECT * FROM sensor_data;', limit=5)
    assert rows == [{'time': '2025-11-26 10:00:00', 'site': None}]
    assert session.queries == ['SELECT * FROM (SELECT * FROM sensor_data) AS _ezdata_query LIMIT 5']


def test_query_does_not_wrap_show():
    handler, session, pool = make_handler([(['TableName', 'TTL(ms)'], [['sensor_data', 'INF']])])
    rows = handler.query('SHOW TABLES', limit=5)
    assert rows == [{'TableName': 'sensor_data', 'TTL(ms)': 'INF'}]
    assert session.queries == ['SHOW TABLES']


def test_query_wraps_existing_larger_limit():
    handler, session, pool = make_handler([(['time'], [['2025-11-26 10:00:00']])])
    handler.query('SELECT * FROM sensor_data LIMIT 100000;', limit=5)
    assert session.queries == ['SELECT * FROM (SELECT * FROM sensor_data LIMIT 100000) AS _ezdata_query LIMIT 5']


def test_query_wraps_when_limit_appears_in_string():
    handler, session, pool = make_handler([(['time'], [['2025-11-26 10:00:00']])])
    handler.query("SELECT * FROM sensor_data WHERE message = 'limit'", limit=5)
    assert session.queries == [
        "SELECT * FROM (SELECT * FROM sensor_data WHERE message = 'limit') AS _ezdata_query LIMIT 5"
    ]


def test_query_caps_rows_returned_by_server():
    handler, session, pool = make_handler([(['time'], [['1'], ['2'], ['3']])])
    rows = handler.query('SELECT * FROM sensor_data', limit=2)
    assert rows == [{'time': '1'}, {'time': '2'}]
    assert session.queries == ['SELECT * FROM (SELECT * FROM sensor_data) AS _ezdata_query LIMIT 2']
    assert session.closed == 1


def test_query_rejects_bound_params():
    handler, session, pool = make_handler()
    with pytest.raises(ValueError, match='bound parameters'):
        handler.query('SELECT * FROM sensor_data', params={'site': 'north'})
    assert session.queries == []


def test_query_accepts_empty_params():
    handler, session, pool = make_handler([(['time'], [['2025-11-26 10:00:00']])])
    rows = handler.query('SELECT * FROM sensor_data', params={}, limit=5)
    assert rows == [{'time': '2025-11-26 10:00:00'}]


def test_query_rejects_negative_limit():
    handler, session, pool = make_handler()
    with pytest.raises(ValueError, match='non-negative'):
        handler.query('SELECT * FROM sensor_data', limit=-1)
    assert session.queries == []


def test_query_rejects_non_string():
    handler, session, pool = make_handler()
    with pytest.raises(ValueError, match='SQL strings'):
        handler.query({'not': 'sql'})
    assert session.queries == []


def test_sample_query_quotes_table():
    handler, session, pool = make_handler()
    assert handler.sample_query('sensor_data', 10) == 'SELECT * FROM "sensor_data" LIMIT 10'


def test_extract_returns_dlt_resource():
    pytest.importorskip('dlt')
    handler, session, pool = make_handler([(['time', 'site'], [['2025-11-26 10:00:00', 'north']])])
    rows = list(handler.extract('sensor_data', backend='pyarrow'))
    assert rows == [{'time': '2025-11-26 10:00:00', 'site': 'north'}]
    assert session.queries == ['SELECT * FROM "sensor_data"']


def test_write_builds_batched_inserts():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    handler.write_batch_size = 2
    records = [
        {
            'time': '2025-11-26 10:00:00',
            'site': 'north',
            'device_id': 'd1',
            'temperature': 21.5,
            'active': True,
            'note': "O'Reilly",
            'created_at': '2025-11-26T10:05:00+08:00',
            'day': date(2025, 11, 26),
            'payload': b'\x0a\x0b',
        },
        {
            'time': 1764135600000,
            'site': 'south',
            'device_id': 'd2',
            'temperature': 30.0,
        },
        {
            'time': datetime(2025, 11, 26, 12, 0, 0),
            'site': 'west',
            'device_id': 'd3',
            'model': 'm3',
            'temperature': None,
        },
    ]
    result = handler.write(records, 'sensor_data')
    assert result == {'written': 3}
    assert len(session.statements) == 2
    assert session.queries == ['DESC "sensor_data"']
    assert session.closed == 3
    first = session.statements[0]
    assert first.startswith(
        'INSERT INTO "sensor_data" '
        '("time", "site", "device_id", "temperature", "active", "note", "created_at", "day", "payload") VALUES'
    )
    assert "'2025-11-26 10:00:00'" in first
    assert "'2025-11-26 05:40:00+00:00'" in first
    assert "'O''Reilly'" in first
    assert "X'0A0B'" in first
    assert "'2025-11-26T10:05:00+08:00'" in first
    assert "'2025-11-26'" in first
    assert 'TRUE' in first
    second = session.statements[1]
    assert second.startswith('INSERT INTO "sensor_data" ("time", "site", "device_id", "model", "temperature") VALUES')
    assert "'2025-11-26 12:00:00'" in second
    assert 'NULL' in second


@pytest.mark.parametrize(
    ('unit', 'value', 'expected'),
    [
        ('s', 1764135600, "'2025-11-26 05:40:00+00:00'"),
        ('ms', 1764135600000, "'2025-11-26 05:40:00+00:00'"),
        ('us', 1764135600000000, "'2025-11-26 05:40:00+00:00'"),
        ('ns', 1764135600123456789, "'2025-11-26 05:40:00.123456789+00:00'"),
    ],
)
def test_write_uses_timestamp_unit(unit, value, expected):
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)], timestamp_unit=unit)
    result = handler.write(
        [{'time': value, 'site': 'north', 'device_id': 'd1', 'temperature': 1.0}],
        'sensor_data',
    )
    assert result == {'written': 1}
    assert expected in session.statements[0]


def test_write_serializes_json_and_nan():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    handler.write(
        [
            {
                'time': '2025-11-26T10:00:00+00:00',
                'site': 'north',
                'device_id': 'd1',
                'temperature': float('nan'),
                'note': {'source': 'plc'},
            }
        ],
        'sensor_data',
    )
    sql = session.statements[0]
    assert "'NaN'" in sql
    assert '\'{"source": "plc"}\'' in sql


def test_write_accepts_generator_and_dlt_resource():
    pytest.importorskip('dlt')
    import dlt

    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS), (COLUMN_NAMES, SCHEMA_ROWS)])
    rows = [
        {'time': '2025-11-26T10:00:00+00:00', 'site': 'north', 'device_id': 'd1', 'temperature': 1.0},
        {'time': '2025-11-26T10:01:00+00:00', 'site': 'north', 'device_id': 'd1', 'temperature': 2.0},
    ]
    assert handler.write((row for row in rows), 'sensor_data') == {'written': 2}

    @dlt.resource(name='sensor_data')
    def resource():
        yield from rows

    assert handler.write(resource, 'sensor_data') == {'written': 2}
    assert len(session.statements) == 2
    assert session.queries == ['DESC "sensor_data"', 'DESC "sensor_data"']


def test_write_rejects_unknown_mode():
    handler, session, pool = make_handler()
    with pytest.raises(ValueError, match='append'):
        handler.write([], 'sensor_data', mode='replace')
    assert session.queries == []


def test_write_empty_data_returns_zero():
    handler, session, pool = make_handler()
    assert handler.write([], 'sensor_data') == {'written': 0}
    assert session.queries == []


def test_write_rejects_unknown_timestamp_unit():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)], timestamp_unit='minutes')
    with pytest.raises(ValueError, match='timestamp_unit'):
        handler.write(
            [{'time': 1764135600, 'site': 'north', 'device_id': 'd1', 'temperature': 1.0}],
            'sensor_data',
        )
    assert session.queries == []


def test_write_rejects_unknown_column():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    with pytest.raises(ValueError, match='unknown columns'):
        handler.write(
            [{'time': '2025-11-26 10:00:00', 'site': 'north', 'device_id': 'd1', 'unknown': 1}],
            'sensor_data',
        )


def test_write_requires_time_column():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    with pytest.raises(ValueError, match='missing time column'):
        handler.write([{'site': 'north', 'device_id': 'd1', 'temperature': 1.0}], 'sensor_data')


def test_write_requires_field_column():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    with pytest.raises(ValueError, match='FIELD'):
        handler.write(
            [{'time': '2025-11-26 10:00:00', 'site': 'north', 'device_id': 'd1'}],
            'sensor_data',
        )


def test_write_rejects_infinite_float():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    with pytest.raises(ValueError, match='non-finite'):
        handler.write(
            [{'time': '2025-11-26 10:00:00', 'site': 'north', 'device_id': 'd1', 'temperature': float('inf')}],
            'sensor_data',
        )


def test_write_matches_columns_case_insensitively():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    handler.write(
        [{'Time': '2025-11-26 10:00:00', 'Site': 'north', 'DEVICE_ID': 'd1', 'Temperature': 1.0}],
        'sensor_data',
    )
    assert '"time", "site", "device_id", "temperature"' in session.statements[0]


def test_write_rejects_duplicate_columns():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    with pytest.raises(ValueError, match='duplicate column'):
        handler.write(
            [{'time': '2025-11-26 10:00:00', 'site': 'north', 'Site': 'south', 'temperature': 1.0}],
            'sensor_data',
        )


def test_close_closes_pool():
    handler, session, pool = make_handler([(COLUMN_NAMES, SCHEMA_ROWS)])
    assert handler._pool is pool
    handler.close()
    assert pool.closed
    assert handler._pool is None

"""Integration tests for the Apache IoTDB handler.

Run against one or more IoTDB 2.0.x endpoints:

    IOTDB_TEST_ENDPOINTS=127.0.0.1:6667,127.0.0.1:6668 \
        python -m pytest api/tests/test_iotdb_handler_integration.py

The default credentials are root/root; override them with IOTDB_TEST_USER and
IOTDB_TEST_PASSWORD. Each test creates and drops a temporary database.
"""

import os
import sys
import uuid
from datetime import date, datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

pytest.importorskip('iotdb')

from ezdata.handlers.iotdb_handler.iotdb_handler import IoTDBHandler

ENDPOINTS = [item.strip() for item in os.environ.get('IOTDB_TEST_ENDPOINTS', '').split(',') if item.strip()]
USER = os.environ.get('IOTDB_TEST_USER', 'root')
PASSWORD = os.environ.get('IOTDB_TEST_PASSWORD', 'root')

pytestmark = pytest.mark.skipif(not ENDPOINTS, reason='set IOTDB_TEST_ENDPOINTS to run IoTDB integration tests')


def _split_endpoint(endpoint):
    host, port = endpoint.rsplit(':', 1)
    return host.strip('[]'), int(port)


def _admin_pool(endpoint, database=None):
    from iotdb.table_session_pool import TableSessionPool, TableSessionPoolConfig

    config = TableSessionPoolConfig(
        node_urls=[endpoint],
        username=USER,
        password=PASSWORD,
        database=database,
        time_zone='UTC',
        enable_redirection=True,
    )
    return TableSessionPool(config)


def _handler(endpoint, database):
    host, port = _split_endpoint(endpoint)
    return IoTDBHandler(
        {
            'host': host,
            'port': port,
            'user': USER,
            'password': PASSWORD,
            'database': database,
            'time_zone': 'UTC',
        }
    )


@pytest.fixture(params=ENDPOINTS)
def endpoint(request):
    return request.param


@pytest.fixture
def test_database(endpoint):
    name = f'ezdata_it_{uuid.uuid4().hex[:8]}'
    pool = _admin_pool(endpoint)
    session = pool.get_session()
    try:
        session.execute_non_query_statement(f'CREATE DATABASE {name}')
        session.execute_non_query_statement(
            f'CREATE TABLE {name}.it_sensor ('
            'time TIMESTAMP TIME, '
            'site STRING TAG, '
            'device_id STRING TAG, '
            'model STRING ATTRIBUTE, '
            'temperature DOUBLE FIELD, '
            'active BOOLEAN FIELD, '
            'note STRING FIELD, '
            'created_at TIMESTAMP FIELD, '
            'day DATE FIELD, '
            'payload BLOB FIELD)'
        )
    except Exception:
        session.close()
        pool.close()
        raise
    session.close()
    pool.close()
    try:
        yield name
    finally:
        cleanup_pool = _admin_pool(endpoint)
        cleanup_session = cleanup_pool.get_session()
        try:
            cleanup_session.execute_non_query_statement(f'DROP DATABASE {name}')
        finally:
            cleanup_session.close()
            cleanup_pool.close()


def test_connection_metadata_query_and_extract(endpoint, test_database):
    handler = _handler(endpoint, test_database)
    try:
        assert handler.test_connection().success
        assert 'it_sensor' in handler.list_tables()
        columns = {column.name: column for column in handler.get_columns('it_sensor')}
        assert columns['time'].comment == 'TIME'
        assert columns['site'].comment == 'TAG'
        assert columns['temperature'].comment == 'FIELD'

        pool = _admin_pool(endpoint, test_database)
        session = pool.get_session()
        try:
            session.execute_non_query_statement(
                f'INSERT INTO {test_database}.it_sensor(site, device_id, time, temperature, active, note) '
                "VALUES ('north', 'd1', '2025-11-26T10:00:00+00:00', 21.5, true, 'hello')"
            )
        finally:
            session.close()
            pool.close()

        rows = handler.query('SELECT time, site, device_id, temperature, active, note FROM it_sensor', limit=10)
        assert len(rows) == 1
        row = rows[0]
        assert row['site'] == 'north'
        assert row['device_id'] == 'd1'
        assert row['temperature'] == 21.5
        assert row['active'] is True
        assert row['note'] == 'hello'
        assert row['time'].to_pydatetime() == datetime(2025, 11, 26, 10, 0, tzinfo=timezone.utc)

        extracted = list(handler.extract('it_sensor'))
        assert len(extracted) == 1
    finally:
        handler.close()


def test_write_and_readback(endpoint, test_database):
    handler = _handler(endpoint, test_database)
    try:
        records = [
            {
                'time': '2025-11-26T10:00:00+00:00',
                'site': 'north',
                'device_id': 'd1',
                'model': 'm1',
                'temperature': 21.5,
                'active': True,
                'note': "O'Reilly",
                'created_at': '2025-11-26T10:05:00+00:00',
                'day': date(2025, 11, 26),
                'payload': b'\x00\xff',
            },
            {
                'time': 1764135600000,
                'site': 'south',
                'device_id': 'd2',
                'temperature': 30.0,
                'active': False,
                'created_at': 1764135600000,
            },
        ]
        assert handler.write(records, 'it_sensor') == {'written': 2}

        rows = handler.query('SELECT * FROM it_sensor', limit=10)
        by_device = {row['device_id']: row for row in rows}
        assert set(by_device) == {'d1', 'd2'}

        first = by_device['d1']
        assert first['time'].to_pydatetime() == datetime(2025, 11, 26, 10, 0, tzinfo=timezone.utc)
        assert first['site'] == 'north'
        assert first['model'] == 'm1'
        assert first['temperature'] == 21.5
        assert first['active'] is True
        assert first['note'] == "O'Reilly"
        assert first['created_at'].to_pydatetime() == datetime(2025, 11, 26, 10, 5, tzinfo=timezone.utc)
        assert first['day'] == date(2025, 11, 26)
        assert first['payload'] == b'\x00\xff'

        second = by_device['d2']
        assert second['time'].to_pydatetime() == datetime(2025, 11, 26, 5, 40, tzinfo=timezone.utc)
        assert second['site'] == 'south'
        assert second['model'] is None
        assert second['temperature'] == 30.0
        assert second['active'] is False
        assert second['note'] is None
        assert second['created_at'].to_pydatetime() == datetime(2025, 11, 26, 5, 40, tzinfo=timezone.utc)
        assert second['day'] is None
        assert second['payload'] is None
    finally:
        handler.close()

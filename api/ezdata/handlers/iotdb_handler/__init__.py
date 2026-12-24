"""Apache IoTDB data source handler."""

from ezdata.handlers.iotdb_handler.connection_args import connection_args, connection_args_example

version = '0.0.1'
name = 'iotdb'
title = 'Apache IoTDB'
family = 'timeseries'
capabilities = ('READ', 'WRITE', 'EXTRACT', 'SCHEMA')
description = 'Apache IoTDB 2.x table model (official Python client, SQL + dlt)'


def load_handler():
    """Lazy-load the handler class so the driver is imported only when used."""
    from ezdata.handlers.iotdb_handler.iotdb_handler import IoTDBHandler

    return IoTDBHandler


def __getattr__(attr):
    if attr == 'Handler':
        return load_handler()
    raise AttributeError(attr)


__all__ = [
    'Handler',
    'capabilities',
    'connection_args',
    'connection_args_example',
    'description',
    'family',
    'load_handler',
    'name',
    'title',
    'version',
]

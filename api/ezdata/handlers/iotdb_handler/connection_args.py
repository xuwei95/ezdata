"""Apache IoTDB connection arguments."""

from collections import OrderedDict

from ezdata.handlers.const import ARG_TYPE

connection_args = OrderedDict(
    host={
        'type': ARG_TYPE.STR,
        'description': 'IoTDB host name or IP. In Docker deployments use the service name or host.docker.internal.',
        'required': True,
        'label': 'Host',
    },
    port={
        'type': ARG_TYPE.INT,
        'description': 'IoTDB DataNode RPC port (6667 by default).',
        'required': True,
        'label': 'Port',
    },
    user={
        'type': ARG_TYPE.STR,
        'description': 'IoTDB username.',
        'required': True,
        'label': 'User',
    },
    password={
        'type': ARG_TYPE.PWD,
        'description': 'IoTDB password.',
        'required': True,
        'label': 'Password',
        'secret': True,
    },
    database={
        'type': ARG_TYPE.STR,
        'description': 'Database used for table-model queries and writes.',
        'required': True,
        'label': 'Database',
    },
    time_zone={
        'type': ARG_TYPE.STR,
        'description': (
            'Optional IANA time zone for parsing timestamps, for example Asia/Shanghai. '
            'Defaults to the apache-iotdb client default (Session.DEFAULT_ZONE_ID), which is '
            'resolved from the host local time zone.'
        ),
        'required': False,
        'label': 'Time zone',
    },
    timestamp_unit={
        'type': ARG_TYPE.STR,
        'description': 'Unit of numeric timestamp values when writing: ms (default), s, us, or ns.',
        'required': False,
        'label': 'Timestamp unit',
    },
)

connection_args_example = OrderedDict(
    host='127.0.0.1',
    port=6667,
    user='root',
    password='root',
    database='iotdb',
    timestamp_unit='ms',
)

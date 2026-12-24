# Apache IoTDB Handler

Connect ezdata to [Apache IoTDB](https://iotdb.apache.org/) 2.x through the
table model. The handler uses the official `apache-iotdb` Python client and a
session pool, so it can be used for connection tests, schema browsing, SQL
queries, ETL extraction, and ETL loads.

## Capabilities

| Capability | Supported |
|---|---|
| Read / native SQL query | Yes |
| Schema (`SHOW TABLES`, `DESC`) | Yes |
| ETL extraction (`EXTRACT`) | Yes |
| ETL write (`WRITE`) | Yes |

## Connection arguments

| Argument | Required | Description |
|---|---|---|
| `host` | Yes | IoTDB DataNode host name or IP. |
| `port` | Yes | DataNode RPC port, usually `6667`. |
| `user` | Yes | IoTDB username. |
| `password` | Yes | IoTDB password. Stored as a secret. |
| `database` | Yes | Database used for queries and writes. |
| `time_zone` | No | IANA time zone used when parsing timestamps (for example `Asia/Shanghai`). Defaults to the apache-iotdb client default (`Session.DEFAULT_ZONE_ID`), which is resolved from the host local time zone. |
| `timestamp_unit` | No | Unit of numeric timestamps in writes: `ms` (default), `s`, `us`, or `ns`. |

The optional dependency is `apache-iotdb>=2.0.10,<3.0`, declared in
`api/ezdata/handlers/iotdb_handler/requirements.txt` and as the `iotdb` extra
in `api/ezdata/pyproject.toml`.

When `time_zone` is omitted, the client's `Session.DEFAULT_ZONE_ID` is used;
with the current 2.0.x client this is the host local time zone (for example
`Asia/Shanghai` on a host configured for China Standard Time).

## Usage

Create a data source of type `iotdb` with the connection arguments above. The
selected database should contain the tables you want to query:

```sql
CREATE DATABASE IF NOT EXISTS iotdb;
CREATE TABLE IF NOT EXISTS iotdb.sensor_data (
    time TIMESTAMP TIME,
    site STRING TAG,
    device_id STRING TAG,
    temperature DOUBLE FIELD,
    status BOOLEAN FIELD
);
```

Native queries run against the table model:

```sql
SELECT time, site, device_id, temperature
FROM sensor_data
WHERE site = 'north'
ORDER BY time DESC
LIMIT 100;
```

For ETL loads, choose this data source as the target, select an existing table,
and use append mode. The table must define one `TIME` column and at least one
`FIELD` column. Each record must contain the table's `TIME` column; rows are
written in batches with multi-row `INSERT` statements. Timestamp values can be
ISO strings, `datetime` values, or numeric values interpreted through
`timestamp_unit`.

The handler is discovered automatically from the `iotdb_handler` package, so
no central registration is required.

## Tests

The offline handler tests do not need an IoTDB server:

```bash
python -m pytest api/tests/test_iotdb_handler.py
```

Set `IOTDB_TEST_ENDPOINTS` to run the integration tests against one or more
IoTDB 2.0.x endpoints:

```bash
IOTDB_TEST_ENDPOINTS=127.0.0.1:6667,127.0.0.1:6668 \
  python -m pytest api/tests/test_iotdb_handler_integration.py
```

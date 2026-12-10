"""Floo handler:复用 SqlConnector + postgresql+psycopg2(同 supabase_handler)。

Floo 为 agent 构建的应用提供托管 PostgreSQL;把应用环境里的 DATABASE_URL
整串填入 `url`,或拆成 host/port/user/password/database 逐项填写均可。
"""

from ezdata.handlers.floo_handler.connection_args import connection_args, connection_args_example
from ezdata.handlers.sql_base import SqlConnector


class FlooHandler(SqlConnector):
    name = 'floo'
    title = 'Floo'
    driver = 'postgresql+psycopg2'
    default_port = 5432
    connection_args = connection_args
    connection_args_example = connection_args_example

    def _build_url(self) -> str:
        url = super()._build_url()
        # SQLAlchemy 不再接受旧式 postgres:// 前缀,统一成显式驱动形式
        if url.startswith('postgres://'):
            url = 'postgresql+psycopg2://' + url[len('postgres://') :]
        elif url.startswith('postgresql://'):
            url = 'postgresql+psycopg2://' + url[len('postgresql://') :]
        sslmode = self.arg('sslmode')
        if sslmode and 'sslmode=' not in url:
            url += ('&' if '?' in url else '?') + f'sslmode={sslmode}'
        return url

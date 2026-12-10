"""Floo 托管 PostgreSQL 连接参数(仿 supabase_handler,另加 url/sslmode)。"""

from collections import OrderedDict

from ezdata.handlers.const import ARG_TYPE

connection_args = OrderedDict(
    url={
        'type': ARG_TYPE.URL,
        'description': 'URI 形式连接串(如 Floo 应用的 DATABASE_URL)。提供时覆盖其它连接参数。',
        'required': False,
        'label': 'URL',
    },
    host={'type': ARG_TYPE.STR, 'description': '主机(Floo 托管 Postgres 的主机名)。', 'required': True, 'label': 'Host'},
    port={'type': ARG_TYPE.INT, 'description': '端口。', 'required': True, 'label': 'Port'},
    user={'type': ARG_TYPE.STR, 'description': '用户名。', 'required': True, 'label': 'User'},
    password={'type': ARG_TYPE.PWD, 'description': '密码。', 'required': True, 'label': 'Password', 'secret': True},
    database={'type': ARG_TYPE.STR, 'description': '数据库名。', 'required': True, 'label': 'Database'},
    sslmode={'type': ARG_TYPE.STR, 'description': '连接 sslmode(如 require)。', 'required': False, 'label': 'sslmode'},
)

connection_args_example = OrderedDict(
    host='your-db.example.com', port=5432, user='postgres', password='password', database='postgres'
)

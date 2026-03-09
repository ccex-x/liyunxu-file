import os
import tarfile

import dash
from loguru import logger
from dash import dcc, html, Input, Output, State, dash_table, callback_context
import pandas as pd
from sqlalchemy import create_engine, text, inspect
from sqlalchemy.exc import SQLAlchemyError
from influxdb import InfluxDBClient
from influxdb.exceptions import InfluxDBClientError, InfluxDBServerError
import redis
import re
import io
import base64
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

title = "算法辅助自测页面"

# 初始化Dash应用
app = dash.Dash(__name__)
app.title = title

# 常用命令参考数据
mysql_cheatsheet = [
    {"类别": "数据库操作", "命令": "SHOW DATABASES;", "说明": "显示所有数据库"},
    {"类别": "数据库操作", "命令": "USE database_name;", "说明": "选择数据库"},
    {"类别": "数据库操作", "命令": "CREATE DATABASE db_name;", "说明": "创建数据库"},
    {"类别": "数据库操作", "命令": "DROP DATABASE db_name;", "说明": "删除数据库"},
    {"类别": "表操作", "命令": "SHOW TABLES;", "说明": "显示所有表"},
    {"类别": "表操作", "命令": "DESCRIBE table_name;", "说明": "显示表结构"},
    {"类别": "表操作", "命令": "CREATE TABLE table_name (...);", "说明": "创建表"},
    {"类别": "表操作", "命令": "ALTER TABLE table_name ...;", "说明": "修改表结构"},
    {"类别": "表操作", "命令": "DROP TABLE table_name;", "说明": "删除表"},
    {"类别": "数据查询", "命令": "SELECT * FROM table_name;", "说明": "查询所有数据"},
    {"类别": "数据查询", "命令": "SELECT col1, col2 FROM table_name WHERE condition;", "说明": "条件查询"},
    {"类别": "数据查询", "命令": "SELECT * FROM table_name ORDER BY col_name;", "说明": "排序查询"},
    {"类别": "数据查询", "命令": "SELECT * FROM table_name LIMIT 10;", "说明": "限制返回行数"},
    {"类别": "数据操作", "命令": "INSERT INTO table_name VALUES (...);", "说明": "插入数据"},
    {"类别": "数据操作", "命令": "UPDATE table_name SET col=value WHERE condition;", "说明": "更新数据"},
    {"类别": "数据操作", "命令": "DELETE FROM table_name WHERE condition;", "说明": "删除数据"},
]

influxdb_cheatsheet = [
    {"类别": "数据库操作", "命令": "SHOW DATABASES", "说明": "显示所有数据库"},
    {"类别": "数据库操作", "命令": "CREATE DATABASE db_name", "说明": "创建数据库"},
    {"类别": "数据库操作", "命令": "DROP DATABASE db_name", "说明": "删除数据库"},
    {"类别": "数据查询", "命令": "SHOW MEASUREMENTS", "说明": "显示所有measurement"},
    {"类别": "数据查询", "命令": "SHOW FIELD KEYS", "说明": "显示所有字段键"},
    {"类别": "数据查询", "命令": "SHOW TAG KEYS", "说明": "显示所有标签键"},
    {"类别": "数据查询", "命令": "SHOW TAG VALUES WITH KEY=key_name", "说明": "显示特定标签键的值"},
    {"类别": "数据查询", "命令": "SELECT * FROM measurement_name", "说明": "查询measurement所有数据"},
    {"类别": "数据查询", "命令": "SELECT field1, field2 FROM measurement_name", "说明": "查询特定字段"},
    {"类别": "数据查询", "命令": "SELECT * FROM measurement_name WHERE time > now() - 1h", "说明": "时间范围查询"},
    {"类别": "数据查询", "命令": "SELECT * FROM measurement_name WHERE tag_key='tag_value'", "说明": "标签过滤查询"},
    {"类别": "数据查询", "命令": "SELECT MEAN(field_name) FROM measurement_name GROUP BY time(1h)", "说明": "聚合查询"},
    {"类别": "数据查询", "命令": "SELECT * FROM measurement_name LIMIT 10", "说明": "限制返回点数"},
    {"类别": "数据操作", "命令": "INSERT measurement_name,tag1=value1 field1=value1,field2=value2", "说明": "插入数据点"},
    {"类别": "数据操作", "命令": "DELETE FROM measurement_name WHERE time < '2020-01-01'", "说明": "删除旧数据"},
]

redis_cheatsheet = [
    {"类别": "键操作", "命令": "KEYS pattern", "说明": "查找所有符合给定模式pattern的key"},
    {"类别": "键操作", "命令": "EXISTS key", "说明": "检查给定key是否存在"},
    {"类别": "键操作", "命令": "TYPE key", "说明": "返回key所储存的值的类型"},
    {"类别": "键操作", "命令": "DEL key [key ...]", "说明": "删除一个或多个key"},
    {"类别": "键操作", "命令": "EXPIRE key seconds", "说明": "为给定key设置过期时间"},
    {"类别": "键操作", "命令": "TTL key", "说明": "返回给定key的剩余生存时间"},
    {"类别": "字符串操作", "命令": "SET key value", "说明": "设置指定key的值"},
    {"类别": "字符串操作", "命令": "GET key", "说明": "获取指定key的值"},
    {"类别": "字符串操作", "命令": "INCR key", "说明": "将key中储存的数字值增一"},
    {"类别": "字符串操作", "命令": "DECR key", "说明": "将key中储存的数字值减一"},
    {"类别": "哈希操作", "命令": "HSET key field value", "说明": "将哈希表key中的字段field的值设为value"},
    {"类别": "哈希操作", "命令": "HGET key field", "说明": "获取哈希表key中指定字段的值"},
    {"类别": "哈希操作", "命令": "HGETALL key", "说明": "获取哈希表key中所有字段和值"},
    {"类别": "列表操作", "命令": "LPUSH key value [value ...]", "说明": "将一个或多个值插入到列表头部"},
    {"类别": "列表操作", "命令": "RPUSH key value [value ...]", "说明": "将一个或多个值插入到列表尾部"},
    {"类别": "列表操作", "命令": "LRANGE key start stop", "说明": "获取列表指定范围内的元素"},
    {"类别": "集合操作", "命令": "SADD key member [member ...]", "说明": "向集合添加一个或多个成员"},
    {"类别": "集合操作", "命令": "SMEMBERS key", "说明": "返回集合中的所有成员"},
    {"类别": "有序集合操作", "命令": "ZADD key score member [score member ...]", "说明": "向有序集合添加一个或多个成员"},
    {"类别": "有序集合操作", "命令": "ZRANGE key start stop [WITHSCORES]", "说明": "通过索引区间返回有序集合指定区间内的成员"},
    {"类别": "服务器操作", "命令": "INFO [section]", "说明": "获取Redis服务器的各种信息和统计数值"},
    {"类别": "服务器操作", "命令": "DBSIZE", "说明": "返回当前数据库的key的数量"},
    {"类别": "服务器操作", "命令": "FLUSHDB", "说明": "清空当前数据库中的所有key"},
    {"类别": "服务器操作", "命令": "FLUSHALL", "说明": "清空所有数据库中的所有key"},
]


def get_server_ip():
    env_ip = os.environ.get("server_ip")
    if env_ip is None:
        return "localhost"

    return env_ip


server_ip = get_server_ip()


# 应用布局
app.layout = html.Div([
    html.H1(title, style={'textAlign': 'center'}),

    # 数据库类型选择
    html.Div([
        html.H3("选择数据库类型"),
        dcc.RadioItems(
            id='db-type-selector',
            options=[
                {'label': 'MySQL', 'value': 'mysql'},
                {'label': 'InfluxDB', 'value': 'influxdb'},
                {'label': 'Redis', 'value': 'redis'}
            ],
            value='mysql',
            labelStyle={'display': 'inline-block', 'margin-right': '20px'}
        )
    ], className='db-type-section'),

    # 数据库连接配置区域
    html.Div([
        # MySQL连接配置
        html.Div(id='mysql-connection-section', children=[
            html.H3("MySQL数据库连接配置"),
            html.Div([
                html.Label("主机地址"),
                dcc.Input(id='mysql-host-input', type='text', value=server_ip, placeholder='输入主机地址'),

                html.Label("端口"),
                dcc.Input(id='mysql-port-input', type='number', value=3306, placeholder='输入端口号'),

                html.Label("用户名"),
                dcc.Input(id='mysql-user-input', type='text', value='root', placeholder='输入用户名'),

                html.Label("密码"),
                dcc.Input(id='mysql-password-input', type='password', value='ediantec123', placeholder='输入密码'),

                html.Label("数据库名"),
                dcc.Input(id='mysql-database-input', type='text', value='joosee_changsha', placeholder='输入数据库名'),

                html.Label("字符集"),
                dcc.Input(id='mysql-charset-input', type='text', value='utf8mb4', placeholder='输入字符集'),

                html.Button('测试连接', id='mysql-test-connection-button', n_clicks=0),
                html.Div(id='mysql-connection-status')
            ], className='connection-form')
        ], className='connection-section'),

        # InfluxDB连接配置
        html.Div(id='influxdb-connection-section', children=[
            html.H3("InfluxDB数据库连接配置"),
            html.Div([
                html.Label("主机地址"),
                dcc.Input(id='influxdb-host-input', type='text', value=server_ip, placeholder='输入主机地址'),

                html.Label("端口"),
                dcc.Input(id='influxdb-port-input', type='number', value=8086, placeholder='输入端口号'),

                html.Label("用户名"),
                dcc.Input(id='influxdb-user-input', type='text', value='admin', placeholder='输入用户名'),

                html.Label("密码"),
                dcc.Input(id='influxdb-password-input', type='password', value='admin', placeholder='输入密码'),

                html.Label("数据库名"),
                dcc.Input(id='influxdb-database-input', type='text', value='vibration_sensor_data',
                          placeholder='输入数据库名'),

                html.Button('测试连接', id='influxdb-test-connection-button', n_clicks=0),
                html.Div(id='influxdb-connection-status')
            ], className='connection-form')
        ], className='connection-section', style={'display': 'none'}),

        # Redis连接配置
        html.Div(id='redis-connection-section', children=[
            html.H3("Redis数据库连接配置"),
            html.Div([
                html.Label("主机地址"),
                dcc.Input(id='redis-host-input', type='text', value=server_ip, placeholder='输入主机地址'),

                html.Label("端口"),
                dcc.Input(id='redis-port-input', type='number', value=6379, placeholder='输入端口号'),

                html.Label("密码"),
                dcc.Input(id='redis-password-input', type='password', value='ediantec123', placeholder='输入密码（可选）'),

                html.Label("数据库编号"),
                dcc.Input(id='redis-db-input', type='number', value=2, placeholder='输入数据库编号'),

                html.Button('测试连接', id='redis-test-connection-button', n_clicks=0),
                html.Div(id='redis-connection-status')
            ], className='connection-form')
        ], className='connection-section', style={'display': 'none'}),
    ]),

    # 查询区域
    html.Div([
        html.H3("查询"),
        dcc.Textarea(
            id='query-input',
            placeholder='输入查询语句...',
            style={'width': '100%', 'height': 100}
        ),
        html.Div(id='query-help', style={'fontSize': '12px', 'color': '#666', 'margin': '5px 0'}),
        html.Button('执行查询', id='execute-query-button', n_clicks=0),
        html.Div(id='query-status')
    ], className='query-section'),

    # 结果显示区域
    html.Div([
        html.H3("查询结果"),
        html.Div(id='query-result')
    ], className='result-section'),

    # 操作结果区域
    html.Div([
        html.H3("操作结果"),
        html.Div(id='operation-result')
    ], className='result-section'),

    # 数据导入区域 (仅MySQL)
    html.Div(id='data-import-section', children=[
        html.H3("数据导入到MySQL"),
        dcc.Upload(
            id='upload-data',
            children=html.Div([
                '拖放或点击选择CSV文件上传'
            ]),
            style={
                'width': '100%',
                'height': '60px',
                'lineHeight': '60px',
                'borderWidth': '1px',
                'borderStyle': 'dashed',
                'borderRadius': '5px',
                'textAlign': 'center',
                'margin': '10px 0'
            },
            multiple=False
        ),
        html.Div([
            html.Label("目标表名"),
            dcc.Input(id='import-table-name', type='text', placeholder='输入目标表名'),

            html.Label("如果表已存在"),
            dcc.RadioItems(
                id='import-table-exists',
                options=[
                    {'label': '失败', 'value': 'fail'},
                    {'label': '替换', 'value': 'replace'},
                    {'label': '追加', 'value': 'append'}
                ],
                value='fail',
                labelStyle={'display': 'inline-block', 'margin-right': '20px'}
            ),

            html.Label("CSV选项"),
            dcc.Checklist(
                id='csv-options',
                options=[
                    {'label': '包含标题行', 'value': 'header'},
                    {'label': '自动检测数据类型', 'value': 'infer'}
                ],
                value=['header', 'infer']
            ),

            html.Button('预览数据', id='preview-data-button', n_clicks=0, style={'margin-top': '10px'}),
            html.Button('执行导入', id='execute-import-button', n_clicks=0,
                        style={'margin-top': '10px', 'margin-left': '10px'}),

            html.Div(id='import-status')
        ]),

        html.Div([
            html.H4("数据预览"),
            html.Div(id='data-preview')
        ], style={'margin-top': '20px'}),

        html.Div([
            html.H4("列映射"),
            html.Div(id='column-mapping')
        ], style={'margin-top': '20px', 'display': 'none'})
    ], className='import-section'),

    # 文件加密解密区域
    html.Div([
        html.H3("文件加密解密工具"),
        dcc.Tabs([
            dcc.Tab(label='文件加密', children=[
                html.Div([
                    dcc.Upload(
                        id='encrypt-upload',
                        children=html.Div(['拖放或点击选择要加密的文件（最大5MB）']),
                        style={
                            'width': '100%',
                            'height': '60px',
                            'lineHeight': '60px',
                            'borderWidth': '1px',
                            'borderStyle': 'dashed',
                            'borderRadius': '5px',
                            'textAlign': 'center',
                            'margin': '10px 0'
                        },
                        multiple=False,
                        max_size=5 * 1024 * 1024,  # 5MB
                    ),
                    html.Div([
                        html.Label("加密密码"),
                        dcc.Input(id='encrypt-password', type='password', placeholder='输入加密密码'),
                    ]),
                    html.Button('加密文件', id='encrypt-button', n_clicks=0),
                    html.Div(id='encrypt-status'),
                    dcc.Download(id="encrypt-download")
                ]),
            ]),
            dcc.Tab(label='文件解密', children=[
                html.Div([
                    dcc.Upload(
                        id='decrypt-upload',
                        children=html.Div(['拖放或点击选择要解密的文件（最大5MB）']),
                        style={
                            'width': '100%',
                            'height': '60px',
                            'lineHeight': '60px',
                            'borderWidth': '1px',
                            'borderStyle': 'dashed',
                            'borderRadius': '5px',
                            'textAlign': 'center',
                            'margin': '10px 0'
                        },
                        multiple=False,
                        max_size=5 * 1024 * 1024,  # 5MB
                    ),
                    html.Div([
                        html.Label("解密密码"),
                        dcc.Input(id='decrypt-password', type='password', placeholder='输入解密密码'),
                    ]),
                    html.Button('解密文件', id='decrypt-button', n_clicks=0),
                    html.Div(id='decrypt-status'),
                    dcc.Download(id="decrypt-download")
                ]),
            ])
        ])
    ], className='encrypt-decrypt-section'),

    # 命令参考区域
    html.Div([
        html.H3("常用命令参考"),
        dcc.Tabs([
            dcc.Tab(label='MySQL命令参考', children=[
                dash_table.DataTable(
                    id='mysql-cheatsheet',
                    columns=[
                        {"name": "类别", "id": "类别"},
                        {"name": "命令", "id": "命令"},
                        {"name": "说明", "id": "说明"}
                    ],
                    data=mysql_cheatsheet,
                    style_cell={
                        'textAlign': 'left',
                        'padding': '10px',
                        'whiteSpace': 'normal',
                        'height': 'auto',
                    },
                    style_header={
                        'backgroundColor': 'rgb(230, 230, 230)',
                        'fontWeight': 'bold'
                    },
                    style_data={
                        'backgroundColor': 'rgb(248, 248, 248)'
                    },
                    page_size=10,
                    filter_action="native",
                    sort_action="native"
                )
            ]),
            dcc.Tab(label='InfluxDB命令参考', children=[
                dash_table.DataTable(
                    id='influxdb-cheatsheet',
                    columns=[
                        {"name": "类别", "id": "类别"},
                        {"name": "命令", "id": "命令"},
                        {"name": "说明", "id": "说明"}
                    ],
                    data=influxdb_cheatsheet,
                    style_cell={
                        'textAlign': 'left',
                        'padding': '10px',
                        'whiteSpace': 'normal',
                        'height': 'auto',
                    },
                    style_header={
                        'backgroundColor': 'rgb(230, 230, 230)',
                        'fontWeight': 'bold'
                    },
                    style_data={
                        'backgroundColor': 'rgb(248, 248, 248)'
                    },
                    page_size=10,
                    filter_action="native",
                    sort_action="native"
                )
            ]),
            dcc.Tab(label='Redis命令参考', children=[
                dash_table.DataTable(
                    id='redis-cheatsheet',
                    columns=[
                        {"name": "类别", "id": "类别"},
                        {"name": "命令", "id": "命令"},
                        {"name": "说明", "id": "说明"}
                    ],
                    data=redis_cheatsheet,
                    style_cell={
                        'textAlign': 'left',
                        'padding': '10px',
                        'whiteSpace': 'normal',
                        'height': 'auto',
                    },
                    style_header={
                        'backgroundColor': 'rgb(230, 230, 230)',
                        'fontWeight': 'bold'
                    },
                    style_data={
                        'backgroundColor': 'rgb(248, 248, 248)'
                    },
                    page_size=10,
                    filter_action="native",
                    sort_action="native"
                )
            ])
        ])
    ], className='cheatsheet-section')
], className='container')


# 根据数据库类型显示/隐藏相应的连接配置
@app.callback(
    Output('mysql-connection-section', 'style'),
    Output('influxdb-connection-section', 'style'),
    Output('redis-connection-section', 'style'),
    Output('data-import-section', 'style'),
    Input('db-type-selector', 'value')
)
def toggle_sections(db_type):
    if db_type == 'mysql':
        return {'display': 'block'}, {'display': 'none'}, {'display': 'none'}, {'display': 'block'}
    elif db_type == 'influxdb':
        return {'display': 'none'}, {'display': 'block'}, {'display': 'none'}, {'display': 'none'}
    else:  # redis
        return {'display': 'none'}, {'display': 'none'}, {'display': 'block'}, {'display': 'none'}


# 根据数据库类型更新查询帮助文本
@app.callback(
    Output('query-help', 'children'),
    Input('db-type-selector', 'value')
)
def update_query_help(db_type):
    if db_type == 'mysql':
        return "输入SQL查询语句 (SELECT, INSERT, UPDATE, DELETE, etc.)"
    elif db_type == 'influxdb':
        return "输入InfluxQL查询语句"
    else:  # redis
        return "输入Redis命令 (GET, SET, HGETALL, KEYS *, etc.)"


# 测试MySQL数据库连接的回调函数
@app.callback(
    Output('mysql-connection-status', 'children'),
    Input('mysql-test-connection-button', 'n_clicks'),
    State('mysql-host-input', 'value'),
    State('mysql-port-input', 'value'),
    State('mysql-user-input', 'value'),
    State('mysql-password-input', 'value'),
    State('mysql-database-input', 'value'),
    State('mysql-charset-input', 'value'),
    prevent_initial_call=True
)
def test_mysql_connection(n_clicks, host, port, user, password, database, charset):
    if n_clicks > 0:
        try:
            # 创建SQLAlchemy引擎
            connection_string = f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset={charset}"
            engine = create_engine(connection_string)

            # 测试连接
            with engine.connect() as connection:
                result = connection.execute(text("SELECT VERSION() as version"))
                version_info = result.fetchone()

            return html.Div([
                html.Span("连接成功!", style={'color': 'green', 'margin-right': '10px'}),
                html.Span(f"MySQL版本: {version_info[0]}")
            ])
        except SQLAlchemyError as e:
            return html.Span(f"连接失败: {e}", style={'color': 'red', 'margin-left': '10px'})
        except Exception as e:
            return html.Span(f"连接失败: {e}", style={'color': 'red', 'margin-left': '10px'})
    return ""


# 测试InfluxDB数据库连接的回调函数
@app.callback(
    Output('influxdb-connection-status', 'children'),
    Input('influxdb-test-connection-button', 'n_clicks'),
    State('influxdb-host-input', 'value'),
    State('influxdb-port-input', 'value'),
    State('influxdb-user-input', 'value'),
    State('influxdb-password-input', 'value'),
    State('influxdb-database-input', 'value'),
    prevent_initial_call=True
)
def test_influxdb_connection(n_clicks, host, port, user, password, database):
    if n_clicks > 0:
        try:
            client = InfluxDBClient(host=host, port=port, username=user, password=password, database=database)

            # 测试连接
            client.ping()

            # 获取版本信息
            version = client.request('ping', expected_response_code=204).headers.get('X-Influxdb-Version', '未知')

            # 检查数据库是否存在
            databases = client.get_list_database()
            db_exists = any(db['name'] == database for db in databases)

            status_text = f"连接成功! InfluxDB版本: {version}"
            if db_exists:
                status_text += f", 数据库 '{database}' 存在"
            else:
                status_text += f", 数据库 '{database}' 不存在"

            client.close()
            return html.Span(status_text, style={'color': 'green', 'margin-left': '10px'})
        except (InfluxDBClientError, InfluxDBServerError) as e:
            return html.Span(f"连接失败: {e}", style={'color': 'red', 'margin-left': '10px'})
        except Exception as e:
            return html.Span(f"连接失败: {e}", style={'color': 'red', 'margin-left': '10px'})
    return ""


# 测试Redis数据库连接的回调函数
@app.callback(
    Output('redis-connection-status', 'children'),
    Input('redis-test-connection-button', 'n_clicks'),
    State('redis-host-input', 'value'),
    State('redis-port-input', 'value'),
    State('redis-password-input', 'value'),
    State('redis-db-input', 'value'),
    prevent_initial_call=True
)
def test_redis_connection(n_clicks, host, port, password, db):
    if n_clicks > 0:
        try:
            # 创建Redis连接
            r = redis.Redis(host=host, port=port, password=password if password else None, db=db, decode_responses=True)

            # 测试连接
            info = r.info()
            version = info.get('redis_version', '未知')
            connected_clients = info.get('connected_clients', '未知')
            used_memory = info.get('used_memory_human', '未知')
            total_keys = r.dbsize()

            return html.Div([
                html.Span("连接成功!", style={'color': 'green', 'margin-right': '10px'}),
                html.Br(),
                html.Span(f"Redis版本: {version}"),
                html.Br(),
                html.Span(f"连接客户端数: {connected_clients}"),
                html.Br(),
                html.Span(f"已使用内存: {used_memory}"),
                html.Br(),
                html.Span(f"当前数据库键数量: {total_keys}")
            ])
        except redis.ConnectionError as e:
            return html.Span(f"连接失败: {e}", style={'color': 'red', 'margin-left': '10px'})
        except Exception as e:
            return html.Span(f"连接失败: {e}", style={'color': 'red', 'margin-left': '10px'})
    return ""


# 处理文件上传
@app.callback(
    Output('data-preview', 'children'),
    Output('column-mapping', 'children'),
    Output('column-mapping', 'style'),
    Input('upload-data', 'contents'),
    State('upload-data', 'filename'),
    State('csv-options', 'value'),
    prevent_initial_call=True
)
def handle_file_upload(contents, filename, csv_options):
    if contents is not None:
        try:
            # 解析文件内容
            content_type, content_string = contents.split(',')
            decoded = base64.b64decode(content_string)

            # 读取CSV文件
            header = 0 if 'header' in csv_options else None
            df = pd.read_csv(io.StringIO(decoded.decode('utf-8')), header=header)

            # 显示数据预览
            preview_table = dash_table.DataTable(
                data=df.head(10).to_dict('records'),
                columns=[{'name': str(col), 'id': str(col)} for col in df.columns],
                page_size=10,
                style_table={'overflowX': 'auto'},
                style_cell={
                    'textAlign': 'left',
                    'padding': '10px',
                    'whiteSpace': 'normal',
                    'height': 'auto',
                }
            )

            # 创建列映射界面
            column_mapping = html.Div([
                html.H5("列映射设置"),
                html.Table([
                               html.Tr([
                                   html.Th("CSV列名"),
                                   html.Th("数据库列名"),
                                   html.Th("数据类型")
                               ])
                           ] + [
                               html.Tr([
                                   html.Td(col),
                                   html.Td(dcc.Input(value=col, id={'type': 'db-col-name', 'index': i})),
                                   html.Td(dcc.Dropdown(
                                       id={'type': 'data-type', 'index': i},
                                       options=[
                                           {'label': '文本', 'value': 'VARCHAR(255)'},
                                           {'label': '整数', 'value': 'INT'},
                                           {'label': '浮点数', 'value': 'FLOAT'},
                                           {'label': '日期时间', 'value': 'DATETIME'},
                                           {'label': '布尔值', 'value': 'BOOLEAN'}
                                       ],
                                       value='VARCHAR(255)'
                                   ))
                               ]) for i, col in enumerate(df.columns)
                           ])
            ])

            return preview_table, column_mapping, {'display': 'block', 'margin-top': '20px'}

        except Exception as e:
            return html.Div(f"文件处理错误: {e}"), None, {'display': 'none'}

    return html.Div("请上传CSV文件"), None, {'display': 'none'}


# 预览数据
@app.callback(
    Output('import-status', 'children'),
    Input('preview-data-button', 'n_clicks'),
    State('upload-data', 'contents'),
    State('csv-options', 'value'),
    prevent_initial_call=True
)
def preview_data(n_clicks, contents, csv_options):
    if n_clicks > 0 and contents is not None:
        try:
            # 解析文件内容
            content_type, content_string = contents.split(',')
            decoded = base64.b64decode(content_string)

            # 读取CSV文件
            header = 0 if 'header' in csv_options else None
            df = pd.read_csv(io.StringIO(decoded.decode('utf-8')), header=header)

            return html.Span(f"数据预览成功! 共 {len(df)} 行, {len(df.columns)} 列", style={'color': 'green'})

        except Exception as e:
            return html.Span(f"预览错误: {e}", style={'color': 'red'})

    return html.Span("请先上传CSV文件", style={'color': 'gray'})


# 执行数据导入
@app.callback(
    Output('import-status', 'children', allow_duplicate=True),
    Input('execute-import-button', 'n_clicks'),
    State('upload-data', 'contents'),
    State('csv-options', 'value'),
    State('import-table-name', 'value'),
    State('import-table-exists', 'value'),
    State('mysql-host-input', 'value'),
    State('mysql-port-input', 'value'),
    State('mysql-user-input', 'value'),
    State('mysql-password-input', 'value'),
    State('mysql-database-input', 'value'),
    State('mysql-charset-input', 'value'),
    prevent_initial_call=True
)
def execute_import(n_clicks, contents, csv_options, table_name, if_exists,
                   host, port, user, password, database, charset):
    if n_clicks > 0 and contents is not None and table_name:
        try:
            # 解析文件内容
            content_type, content_string = contents.split(',')
            decoded = base64.b64decode(content_string)

            # 读取CSV文件
            header = 0 if 'header' in csv_options else None
            df = pd.read_csv(io.StringIO(decoded.decode('utf-8')), header=header)

            # 创建SQLAlchemy引擎
            connection_string = f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset={charset}"
            engine = create_engine(connection_string)

            # 导入数据到MySQL
            df.to_sql(
                name=table_name,
                con=engine,
                if_exists=if_exists,
                index=False,
                method='multi'  # 使用批量插入提高性能
            )

            # 获取导入后的表信息
            with engine.connect() as connection:
                result = connection.execute(text(f"SELECT COUNT(*) as count FROM {table_name}"))
                count = result.fetchone()[0]

            return html.Span(f"数据导入成功! 表 '{table_name}' 现在有 {count} 行数据", style={'color': 'green'})

        except Exception as e:
            return html.Span(f"导入错误: {e}", style={'color': 'red'})

    return html.Span("请先上传CSV文件并指定表名", style={'color': 'gray'})


# 执行查询的回调函数
@app.callback(
    Output('query-result', 'children'),
    Output('operation-result', 'children'),
    Output('query-status', 'children'),
    Input('execute-query-button', 'n_clicks'),
    State('db-type-selector', 'value'),
    State('mysql-host-input', 'value'),
    State('mysql-port-input', 'value'),
    State('mysql-user-input', 'value'),
    State('mysql-password-input', 'value'),
    State('mysql-database-input', 'value'),
    State('mysql-charset-input', 'value'),
    State('influxdb-host-input', 'value'),
    State('influxdb-port-input', 'value'),
    State('influxdb-user-input', 'value'),
    State('influxdb-password-input', 'value'),
    State('influxdb-database-input', 'value'),
    State('redis-host-input', 'value'),
    State('redis-port-input', 'value'),
    State('redis-password-input', 'value'),
    State('redis-db-input', 'value'),
    State('query-input', 'value'),
    prevent_initial_call=True
)
def execute_query(n_clicks, db_type, mysql_host, mysql_port, mysql_user, mysql_password,
                  mysql_database, mysql_charset, influxdb_host, influxdb_port, influxdb_user,
                  influxdb_password, influxdb_database, redis_host, redis_port, redis_password,
                  redis_db, query):
    if n_clicks > 0 and query:
        try:
            if db_type == 'mysql':
                # MySQL查询处理
                return execute_mysql_query(mysql_host, mysql_port, mysql_user,
                                           mysql_password, mysql_database, mysql_charset, query)
            elif db_type == 'influxdb':
                # InfluxDB查询处理
                return execute_influxdb_query(influxdb_host, influxdb_port, influxdb_user,
                                              influxdb_password, influxdb_database, query)
            else:
                # Redis查询处理
                return execute_redis_query(redis_host, redis_port, redis_password,
                                           redis_db, query)

        except Exception as e:
            return None, None, html.Span(f"错误: {e}", style={'color': 'red'})

    return None, None, html.Span("请输入查询语句并点击执行", style={'color': 'gray'})


def execute_mysql_query(host, port, user, password, database, charset, query):
    """执行MySQL查询"""
    try:
        # 创建SQLAlchemy引擎
        connection_string = f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset={charset}"
        engine = create_engine(connection_string)

        # 执行查询
        with engine.connect() as connection:
            # 判断查询类型
            query_lower = query.strip().lower()
            is_select = query_lower.startswith('select') or query_lower.startswith('show') or query_lower.startswith(
                'describe')

            if is_select:
                # 对于SELECT查询，使用pandas读取结果
                df = pd.read_sql_query(text(query), connection)

                if not df.empty:
                    # 显示结果
                    table = dash_table.DataTable(
                        data=df.to_dict('records'),
                        columns=[{'name': col, 'id': col} for col in df.columns],
                        page_size=10,
                        style_table={'overflowX': 'auto'},
                        style_cell={
                            'textAlign': 'left',
                            'padding': '10px',
                            'whiteSpace': 'normal',
                            'height': 'auto',
                        },
                        export_format='csv'
                    )

                    return table, None, html.Span("查询成功!", style={'color': 'green'})
                else:
                    return None, None, html.Span("查询成功，但未返回任何数据。", style={'color': 'green'})
            else:
                # 对于非SELECT查询，直接执行
                result = connection.execute(text(query))
                connection.commit()

                # 获取影响的行数
                rowcount = result.rowcount

                # 对于DDL语句，尝试获取表结构信息
                operation_info = html.Div([
                    html.H4("操作执行信息"),
                    html.P(f"影响的行数: {rowcount}"),
                    html.P("语句已成功执行并提交。")
                ])

                # 如果是CREATE TABLE语句，尝试获取表结构
                if query_lower.startswith('create table'):
                    try:
                        # 提取表名
                        match = re.search(r'create table\s+([^\s(]+)', query_lower)
                        if match:
                            table_name = match.group(1).strip('`')

                            # 获取表结构
                            df_desc = pd.read_sql_query(text(f"DESCRIBE {table_name}"), connection)

                            desc_table = dash_table.DataTable(
                                data=df_desc.to_dict('records'),
                                columns=[{'name': col, 'id': col} for col in df_desc.columns],
                                page_size=10,
                                style_table={'overflowX': 'auto'},
                            )

                            operation_info = html.Div([
                                html.H4("操作执行信息"),
                                html.P(f"影响的行数: {rowcount}"),
                                html.P("语句已成功执行并提交。"),
                                html.H4("表结构"),
                                desc_table
                            ])
                    except:
                        pass  # 如果获取表结构失败，忽略错误

                return None, operation_info, html.Span("执行完成!", style={'color': 'green'})

    except SQLAlchemyError as e:
        return None, None, html.Span(f"MySQL查询错误: {e}", style={'color': 'red'})
    except Exception as e:
        return None, None, html.Span(f"MySQL错误: {e}", style={'color': 'red'})


def execute_influxdb_query(host, port, user, password, database, query):
    """执行InfluxDB查询"""
    try:
        client = InfluxDBClient(host=host, port=port, username=user, password=password, database=database)

        # 执行查询
        result = client.query(query)

        # 处理结果
        if not result:
            return None, None, html.Span("查询成功，但未返回任何数据。", style={'color': 'green'})

        # 将结果转换为DataFrame
        points = list(result.get_points())

        if not points:
            return None, None, html.Span("查询成功，但未返回任何数据。", style={'color': 'green'})

        df = pd.DataFrame(points)

        # 处理时间列
        if 'time' in df.columns:
            df['time'] = pd.to_datetime(df['time']).dt.strftime('%Y-%m-%d %H:%M:%S')

        # 创建结果表格
        table = dash_table.DataTable(
            data=df.to_dict('records'),
            columns=[{'name': col, 'id': col} for col in df.columns],
            page_size=10,
            style_table={'overflowX': 'auto'},
            style_cell={
                'textAlign': 'left',
                'padding': '10px',
                'whiteSpace': 'normal',
                'height': 'auto',
            },
            export_format='csv'
        )

        client.close()
        return table, None, html.Span("InfluxQL查询成功!", style={'color': 'green'})

    except (InfluxDBClientError, InfluxDBServerError) as e:
        return None, None, html.Span(f"InfluxDB查询错误: {e}", style={'color': 'red'})
    except Exception as e:
        return None, None, html.Span(f"InfluxDB错误: {e}", style={'color': 'red'})


def execute_redis_query(host, port, password, db, query):
    """执行Redis查询"""
    try:
        # 创建Redis连接
        r = redis.Redis(host=host, port=port, password=password if password else None, db=db, decode_responses=True)

        # 解析查询命令
        commands = query.strip().split()
        if not commands:
            return None, None, html.Span("请输入有效的Redis命令", style={'color': 'red'})

        command = commands[0].upper()
        args = commands[1:]

        # 执行命令
        result = r.execute_command(command, *args)

        # 处理不同类型的返回结果
        if result is None:
            return None, html.Div([
                html.H4("操作执行信息"),
                html.P("命令执行成功，但未返回任何数据。")
            ]), html.Span("命令执行成功!", style={'color': 'green'})

        # 将结果转换为适合显示的格式
        if isinstance(result, (str, int, float)):
            # 简单类型直接显示
            result_table = html.Div([
                html.H4("查询结果"),
                html.Pre(str(result))
            ])
            return result_table, None, html.Span("Redis命令执行成功!", style={'color': 'green'})

        elif isinstance(result, list):
            # 列表类型转换为表格
            if not result:
                return None, html.Div([
                    html.H4("操作执行信息"),
                    html.P("命令执行成功，但未返回任何数据。")
                ]), html.Span("命令执行成功!", style={'color': 'green'})

            # 处理不同类型的列表元素
            if all(isinstance(item, (str, int, float)) for item in result):
                # 简单列表
                df = pd.DataFrame(result, columns=['值'])
                table = dash_table.DataTable(
                    data=df.to_dict('records'),
                    columns=[{'name': '值', 'id': '值'}],
                    page_size=10,
                    style_table={'overflowX': 'auto'},
                    style_cell={
                        'textAlign': 'left',
                        'padding': '10px',
                        'whiteSpace': 'normal',
                        'height': 'auto',
                    }
                )
                return table, None, html.Span("Redis命令执行成功!", style={'color': 'green'})
            else:
                # 复杂列表（如HGETALL的结果）
                # 尝试将列表转换为键值对
                if len(result) % 2 == 0:
                    keys = result[::2]
                    values = result[1::2]
                    df = pd.DataFrame({'键': keys, '值': values})
                    table = dash_table.DataTable(
                        data=df.to_dict('records'),
                        columns=[{'name': '键', 'id': '键'}, {'name': '值', 'id': '值'}],
                        page_size=10,
                        style_table={'overflowX': 'auto'},
                        style_cell={
                            'textAlign': 'left',
                            'padding': '10px',
                            'whiteSpace': 'normal',
                            'height': 'auto',
                        }
                    )
                    return table, None, html.Span("Redis命令执行成功!", style={'color': 'green'})
                else:
                    # 无法处理的复杂结构，直接显示原始结果
                    result_table = html.Div([
                        html.H4("查询结果"),
                        html.Pre(str(result))
                    ])
                    return result_table, None, html.Span("Redis命令执行成功!", style={'color': 'green'})

        elif isinstance(result, dict):
            # 字典类型转换为表格
            df = pd.DataFrame(list(result.items()), columns=['键', '值'])
            table = dash_table.DataTable(
                data=df.to_dict('records'),
                columns=[{'name': '键', 'id': '键'}, {'name': '值', 'id': '值'}],
                page_size=10,
                style_table={'overflowX': 'auto'},
                style_cell={
                    'textAlign': 'left',
                    'padding': '10px',
                    'whiteSpace': 'normal',
                    'height': 'auto',
                }
            )
            return table, None, html.Span("Redis命令执行成功!", style={'color': 'green'})

        else:
            # 其他类型直接显示
            result_table = html.Div([
                html.H4("查询结果"),
                html.Pre(str(result))
            ])
            return result_table, None, html.Span("Redis命令执行成功!", style={'color': 'green'})

    except redis.RedisError as e:
        return None, None, html.Span(f"Redis命令错误: {e}", style={'color': 'red'})
    except Exception as e:
        return None, None, html.Span(f"Redis错误: {e}", style={'color': 'red'})


# 文件加密功能
def encrypt_file(file_content, filename, password):
    """加密文件并返回加密后的tar.gz文件"""
    # 从密码派生密钥
    salt = b'salt_' + os.urandom(12)  # 使用随机盐
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(password.encode()))
    fernet = Fernet(key)

    # 加密文件内容
    encrypted_content = fernet.encrypt(file_content)

    # 创建内存中的tar.gz文件
    tar_buffer = io.BytesIO()
    with tarfile.open(fileobj=tar_buffer, mode='w:gz') as tar:
        # 创建加密文件的tarinfo
        info = tarfile.TarInfo(name=f"{filename}.enc")
        info.size = len(encrypted_content)

        # 将加密文件添加到tar包中
        encrypted_file = io.BytesIO(encrypted_content)
        tar.addfile(info, encrypted_file)

        # 添加盐值文件到tar包中
        salt_info = tarfile.TarInfo(name="salt.bin")
        salt_info.size = len(salt)
        salt_file = io.BytesIO(salt)
        tar.addfile(salt_info, salt_file)

    tar_data = tar_buffer.getvalue()
    tar_buffer.close()

    return tar_data


# 文件解密功能
def decrypt_file(file_content, password):
    """解密文件并返回原始文件"""
    # 从tar.gz中提取文件
    logger.info(f"解压模型文件")
    tar_buffer = io.BytesIO(file_content)
    with tarfile.open(fileobj=tar_buffer, mode='r:gz') as tar:
        # 获取所有成员文件
        members = tar.getmembers()

        # 查找加密文件和盐值文件
        enc_file = None
        salt_file = None

        for member in members:
            if member.name.endswith('.enc'):
                enc_file = member
            elif member.name == 'salt.bin':
                salt_file = member

        if not enc_file or not salt_file:
            raise ValueError("无效的加密文件格式")

        # 提取盐值
        salt_extracted = tar.extractfile(salt_file).read()

        # 提取加密内容
        encrypted_content = tar.extractfile(enc_file).read()

    tar_buffer.close()

    # 从密码和盐值派生密钥
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt_extracted,
        iterations=100000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(password.encode()))
    fernet = Fernet(key)

    # 解密文件内容
    try:
        logger.info(f"解密模型文件")
        decrypted_content = fernet.decrypt(encrypted_content)
    except Exception:
        msg = "密码错误或文件已损坏"
        logger.info(msg)
        raise ValueError(msg)

    return decrypted_content, enc_file.name.replace('.enc', '')


# 文件加密回调
@app.callback(
    Output('encrypt-download', 'data'),
    Output('encrypt-status', 'children'),
    Input('encrypt-button', 'n_clicks'),
    State('encrypt-upload', 'contents'),
    State('encrypt-upload', 'filename'),
    State('encrypt-password', 'value'),
    prevent_initial_call=True
)
def handle_encryption(n_clicks, contents, filename, password):
    if n_clicks == 0 or not contents or not password:
        return None, html.Span("请上传文件并输入密码", style={'color': 'red'})

    try:
        # 解析上传的文件内容
        content_type, content_string = contents.split(',')
        decoded = base64.b64decode(content_string)

        # 加密文件
        encrypted_tar = encrypt_file(decoded, filename, password)

        # 返回加密后的文件
        return dcc.send_bytes(encrypted_tar, f"{filename}.encrypted.tar.gz"), html.Span("加密成功！文件已准备下载。",
                                                                                        style={'color': 'green'})

    except Exception as e:
        return None, html.Span(f"加密失败: {str(e)}", style={'color': 'red'})


# 文件解密回调
@app.callback(
    Output('decrypt-download', 'data'),
    Output('decrypt-status', 'children'),
    Input('decrypt-button', 'n_clicks'),
    State('decrypt-upload', 'contents'),
    State('decrypt-upload', 'filename'),
    State('decrypt-password', 'value'),
    prevent_initial_call=True
)
def handle_decryption(n_clicks, contents, filename, password):
    if n_clicks == 0 or not contents or not password:
        return None, html.Span("请上传加密文件并输入密码", style={'color': 'red'})

    try:
        # 解析上传的文件内容
        content_type, content_string = contents.split(',')
        decoded = base64.b64decode(content_string)

        # 解密文件
        decrypted_content, original_filename = decrypt_file(decoded, password)

        # 返回解密后的文件
        return dcc.send_bytes(decrypted_content, original_filename), html.Span("解密成功！文件已准备下载。",
                                                                               style={'color': 'green'})

    except ValueError as e:
        return None, html.Span(f"解密失败: {str(e)}", style={'color': 'red'})
    except Exception as e:
        return None, html.Span(f"处理文件时出错: {str(e)}", style={'color': 'red'})


# 添加CSS样式
app.index_string = '''
<!DOCTYPE html>
<html>
    <head>
        {%metas%}
        <title>{%title%}</title>
        {%favicon%}
        {%css%}
        <style>
            body {
                font-family: Arial, sans-serif;
                margin: 0;
                padding: 20px;
                background-color: #f5f5f5;
            }
            .container {
                max-width: 1200px;
                margin: 0 auto;
                background: white;
                padding: 20px;
                border-radius: 8px;
                box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            }
            .connection-form {
                display: grid;
                grid-template-columns: 100px 200px;
                gap: 10px;
                align-items: center;
                margin-bottom: 15px;
            }
            .db-type-section, .connection-section, .query-section, .result-section, 
            .cheatsheet-section, .import-section, .encrypt-decrypt-section {
                margin-bottom: 30px;
                padding: 15px;
                border: 1px solid #ddd;
                border-radius: 5px;
            }
            input, textarea {
                padding: 8px;
                border: 1px solid #ccc;
                border-radius: 4px;
                width: 200px;
            }
            textarea {
                width: 100%;
            }
            button {
                padding: 8px 16px;
                background-color: #4CAF50;
                color: white;
                border: none;
                border-radius: 4px;
                cursor: pointer;
                margin-top: 10px;
            }
            button:hover {
                background-color: #45a049;
            }
            h1, h3, h4, h5 {
                color: #333;
            }
            label {
                font-weight: bold;
            }
            .cheatsheet-section {
                background-color: #f9f9f9;
            }
            .Tab {
                background-color: #f1f1f1;
                border: 1px solid #ccc;
                border-bottom: none;
                padding: 6px 12px;
                cursor: pointer;
            }
            .Tab--selected {
                background-color: #e6e6e6;
                border-bottom: 1px solid white;
            }
            table {
                width: 100%;
                border-collapse: collapse;
            }
            th, td {
                border: 1px solid #ddd;
                padding: 8px;
                text-align: left;
            }
            th {
                background-color: #f2f2f2;
            }
        </style>
    </head>
    <body>
        {%app_entry%}
        <footer>
            {%config%}
            {%scripts%}
            {%renderer%}
        </footer>
    </body>
</html>
'''

# 运行应用
if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=8050)
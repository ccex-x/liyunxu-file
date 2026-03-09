import pandas as pd
from loguru import logger
from influxdb import InfluxDBClient

from sqlalchemy.engine.create import create_engine


class Mysql:
    def __init__(self, host: str, port: int = 3306, username: str = "root",
                 password: str = "ediantec123", dbname: str = "joosee_changsha"):

        _url_format = "mysql+pymysql://{username}:{password}@{host}:{port}/{dbname}?charset=utf8"
        url = _url_format.format(username=username, password=password, host=host, port=port, dbname=dbname)
        self.engine = create_engine(url, pool_size=30, max_overflow=20, pool_recycle=3600,
                                    pool_timeout=5, pool_pre_ping=True)
        logger.info(f"连接到Mysql数据库服务器：{self.engine}")
        self.connect()

    def connect(self):
        try:
            self.engine.connect()
        except Exception as e:
            log_str = f"连接mysql失败: {e}"
            logger.error(log_str)
            raise Exception(log_str) from e  # 重新抛出异常，以便上层处理

    def query(self, _query_cmd: str):
        try:
            _query_data = pd.read_sql(_query_cmd, self.engine)
            # 保活
        except BaseException as e:
            log_str = f"mysql查询失败：{e}\n" \
                      f"请检查_query_cmd: {_query_cmd}"
            logger.error(log_str)
            return pd.DataFrame()
        if _query_data.empty:
            logger.debug(f'mysql数据查询为空，请检查查询语句: {_query_cmd}')
        return _query_data

    def close(self):
        self.engine.dispose()


class InfluxDB:
    def __init__(self, host: str, port: int = 8086, username: str = "admin", password: str = "admin",
                 dbname: str = "vibration_sensor_data"):
        self.client = InfluxDBClient(host=host, port=port, username=username, password=password, database=dbname)
        self.connect()
        logger.info(f"连接到Influxdb数据库服务器：{self.client}")

    def connect(self):
        # 测试与InfluxDB的连接是否仍然有效
        try:
            # 使用ping方法测试连接
            self.client.ping()
        except Exception as e:
            log_str = f"连接InfluxDB失败: {e}"
            logger.error(log_str)
            raise Exception(log_str) from e  # 重新抛出异常，以便上层处理

    def query(self, _query_cmd: str):
        try:
            _result = self.client.query(_query_cmd)
        except BaseException as e:
            logger.error(f"influxdb查询失败：{e}, \n_query_cmd: {_query_cmd}")
            return pd.DataFrame()

        _query_data = pd.DataFrame(list(_result.get_points()))
        if _query_data.empty:
            logger.debug(f'influxdb数据查询为空，请检查查询语句: {_query_cmd}')
        return _query_data

    def close(self):
        self.client.close()

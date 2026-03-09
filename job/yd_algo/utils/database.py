from abc import abstractmethod

import pandas as pd
import redis
from loguru import logger
from sqlalchemy import text
from influxdb import InfluxDBClient
from sqlalchemy.engine.create import create_engine

from yd_algo.config.database_config import DataBaseConfig
from yd_algo.utils.decorator import metric_time


class Database:
    def __init__(self, dbconfig: DataBaseConfig):
        self._kwargs = dbconfig.database_config

    def get_kwargs(self, db_type):
        """

        :param db_type: mysql, influxdb, redis
        :return:
        """
        return self._kwargs.get(db_type)

    @abstractmethod
    def init(self):
        pass

    @abstractmethod
    def connect(self):
        pass

    @abstractmethod
    def query(self, _query_cmd: str) -> pd.DataFrame:
        pass

    @abstractmethod
    def close(self):
        pass


class InfluxDB(Database):
    def __init__(self, dbconfig: DataBaseConfig):
        super().__init__(dbconfig)
        self.client = None

        self.init()

    def init(self):
        _kwargs = self.get_kwargs("influxdb")
        self.client = InfluxDBClient(host=_kwargs.get("host"), port=_kwargs.get("port"),
                                     username=_kwargs.get("username"), password=_kwargs.get("password"),
                                     database=_kwargs.get("dbname"), pool_size=100)
        self.connect()
        logger.info(self.client)

    def connect(self):
        # 测试与InfluxDB的连接是否仍然有效
        try:
            # 使用ping方法测试连接
            self.client.ping()
        except Exception as e:
            log_str = f"连接InfluxDB失败: {e}"
            logger.error(log_str)
            raise Exception(log_str) from e  # 重新抛出异常，以便上层处理

    @metric_time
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


class Mysql(Database):
    def __init__(self, dbconfig: DataBaseConfig):
        super().__init__(dbconfig)

        self.engine = None
        self.initial_dbname = None

        self.init()

    def init(self):
        _url_format = "mysql+pymysql://{username}:{password}@{host}:{port}/{dbname}?charset=utf8"
        url = _url_format.format(**self.get_kwargs("mysql"))
        self.engine = create_engine(url, pool_size=30, max_overflow=20, pool_recycle=3600,
                                    pool_timeout=5, pool_pre_ping=True)
        self.connect()
        logger.info(self.engine)
        self.initial_dbname = self.query("select database()").iloc[0, 0]

    def switch_db(self, db_name):
        with self.engine.connect() as conn:
            conn.execute(text(f"create database if not exists {db_name}"))
            conn.execute(text(f"use {db_name}"))
            conn.commit()

    def switch_back(self):
        self.switch_db(self.initial_dbname)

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

    def delete(self, _query_cmd: str):
        try:
            with self.engine.connect() as conn:
                conn.execute(text(_query_cmd))
                conn.commit()
        except Exception as e:
            logger.warning(f"删除语句执行异常：{e}, {_query_cmd}")

    def close(self):
        self.engine.dispose()


class VerifyMysql(Database):
    def __init__(self, dbconfig: DataBaseConfig):
        super().__init__(dbconfig)

        self.engine = None
        self.initial_dbname = None
        read_timeout = self.get_kwargs("mysql").get("read_timeout")
        self.connection_config = {} if read_timeout is None else {'read_timeout': read_timeout}

        self.init()

    def init(self):
        try:
            _url_format = "mysql+mysqlconnector://{username}:{password}@{host}:{port}/{dbname}?charset=utf8"
            connection_str = _url_format.format(**self.get_kwargs("mysql"))
            self.engine = create_engine(connection_str, pool_size=30, max_overflow=20, pool_recycle=3600,
                                        pool_timeout=5, pool_pre_ping=True,
                                        connect_args=self.connection_config)
            logger.info(self.engine)
        except Exception as e:
            logger.error(f"创建SQLAlchemy引擎失败: {e}")
            raise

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


class Redis(Database):
    def __init__(self, dbconfig: DataBaseConfig):
        super().__init__(dbconfig)
        self.client = None

        self.init()

    def init(self):
        _kwargs = self.get_kwargs("redis")
        self.client = redis.Redis(host=_kwargs.get("host"), port=_kwargs.get("port"),
                                  password=_kwargs.get("password"),
                                  db=_kwargs.get("dbname"))

    def set(self, *args, **kwargs):
        return self.client.set(*args, **kwargs)

    def delete(self, key):
        self.client.delete(key)
try:
    import gevent.monkey
    gevent.monkey.patch_all()
except ImportError:
    pass

import argparse
import importlib
import os
import logging
import sys
import time
import traceback

from loguru import logger
import pandas as pd

"""https://pawamoy.github.io/posts/unify-logging-for-a-gunicorn-uvicorn-app/"""

from gunicorn.app.base import BaseApplication
from gunicorn.glogging import Logger

from yd_algo.deployment import config_center
from loguru import logger


def handler_app(environ, start_response):
    response_body = b'Works fine'
    status = '200 OK'

    response_headers = [
        ('Content-Type', 'text/plain'),
    ]

    start_response(status, response_headers)

    return [response_body]


class InterceptHandler(logging.Handler):
    def emit(self, record):
        # get corresponding Loguru level if it exists
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        # find caller from where originated the logged message
        frame, depth = sys._getframe(6), 6
        while frame and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1

        logger.opt(depth=depth, exception=record.exc_info).log(
            level, record.getMessage()
        )


class StubbedGunicornLogger(Logger):
    def setup(self, cfg):
        handler = logging.NullHandler()
        self.error_logger = logging.getLogger("gunicorn.error")
        self.error_logger.addHandler(handler)
        self.access_logger = logging.getLogger("gunicorn.access")
        self.access_logger.addHandler(handler)
        self.error_logger.setLevel(os.environ.get("LOG_LEVEL"))
        self.access_logger.setLevel(logging.WARNING)


class StandaloneApplication(BaseApplication):
    def __init__(self, app, options=None):
        self.options = options or {}
        self.application = app
        super().__init__()

    def load_config(self):
        config = {
            key: value
            for key, value in self.options.items()
            if key in self.cfg.settings and value is not None
        }
        for key, value in config.items():
            self.cfg.set(key.lower(), value)

    def load(self):
        return self.application


def main(opts):
    config_center.init(_data_dir=opts.data_dir, mode="predict", logger_prefix="yd_algo", _open_debug=opts.debug)

    sql_cmd = "select * from yd_algo_device_info"
    logger.info(f"加载传感器数据静止标准差：{sql_cmd}")
    device_info = config_center.mysql.query(sql_cmd)
    logger.info(f"\n{device_info}")
    device_info.drop(columns="init_time", inplace=True)
    device_info["CAN"] = device_info["CAN"].astype(int)
    device_info["sensorNo"] = device_info["sensorNo"].astype(int)
    config_center.device_info = device_info

    level_name = "DEBUG" if opts.debug else "INFO"
    os.environ["LOG_LEVEL"] = level_name

    intercept_handler = InterceptHandler()
    logging.root.setLevel(level_name)

    seen = set()
    for name in [
        *logging.root.manager.loggerDict.keys(),
        "gunicorn",
        "gunicorn.access",
        "gunicorn.error",
    ]:
        if name not in seen:
            seen.add(name.split(".")[0])
            logging.getLogger(name).handlers = [intercept_handler]

    options = {
        "bind": opts.bind,
        "workers": opts.workers,
        "accesslog": "-",
        "errorlog": "-",
        "worker_class": opts.worker_class,
        "logger_class": StubbedGunicornLogger,
        "preload_app": True,
        # "worker_connections": 100,
        "timeout": 0,
        "graceful_timeout": 0
    }

    app_module = importlib.import_module("yd_algo.deployment.mix_routes")
    StandaloneApplication(app_module.app, options).run()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Sensor Detection Server',
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-d', dest='data_dir')
    parser.add_argument('--debug', dest='debug', action='store_true', help='Enable debug mode')
    parser.add_argument('-b', dest='bind', default="0.0.0.0:5001")
    parser.add_argument('--worker_class', dest='worker_class', default="gunicorn.workers.ggevent.GeventWorker")
    parser.add_argument('-w', dest='workers', type=int, default=8)
    opts = parser.parse_args()
    while True:
        try:
            main(opts)
        except Exception as e:
            traceback.print_exc()
            logger.error(f"gunicorn启动失败：{e}, 等待5秒后重试")
            time.sleep(5)

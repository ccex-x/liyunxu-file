import logging
import os
import sys
from pathlib import Path

from loguru import logger


class InterceptHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        frame, depth = logging.currentframe(), 2
        while frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1

        logger.opt(depth=depth, exception=record.exc_info).log(level, record.getMessage())


def init_logging(_data_dir, logger_prefix="yd_algo", _open_debug=False, extra=False):
    _log_level = "DEBUG" if _open_debug else "INFO"
    log_dir = Path(_data_dir) / "log"
    logger.remove()
    logger.add(sys.stderr, backtrace=False, colorize=True, level=_log_level)
    logger.add(
        os.path.join(log_dir, "{time:%Y-%m-%d}", f'{logger_prefix}_{{time:%Y%m%d%H}}.log'),
        backtrace=False, rotation="1 hour", retention='30 days', encoding='utf-8', colorize=True, level=_log_level
    )

    if extra:
        logger.add(
            os.path.join(log_dir, "{time:%Y-%m-%d}", f'label_{{time:%Y%m%d%H}}.log'),
            backtrace=False, rotation="1 hour", retention='30 days', encoding='utf-8', colorize=True, level=_log_level,
            filter=lambda record: "log_type" in record["extra"] and record["extra"]["log_type"] == "label"
        )

        logger.add(
            os.path.join(log_dir, "{time:%Y-%m-%d}", f'alarm_{{time:%Y%m%d%H}}.log'),
            serialize=False, format="{message}",
            backtrace=False, rotation="1 hour", retention='30 days', encoding='utf-8', colorize=True, level=_log_level,
            filter=lambda record: "log_type" in record["extra"] and record["extra"]["log_type"] == "alarm"
        )

        train_logger = logger.bind(log_type="label")
        alarm_logger = logger.bind(log_type="alarm")

        return train_logger, alarm_logger

    return logger

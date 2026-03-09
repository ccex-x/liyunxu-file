import functools
import time
from contextlib import contextmanager

from loguru import logger


def metric_time(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start = time.time()
        _res = func(*args, **kwargs)
        end = time.time()
        logger.debug(f"{func.__name__}运行时间: {end-start} s")
        return _res

    return wrapper


@contextmanager
def timeit(name: str):
    start = time.time()
    yield
    end = time.time()
    logger.debug(f"{name}运行时间: {end - start} s")

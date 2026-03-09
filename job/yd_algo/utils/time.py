from datetime import datetime, timedelta
import pytz

import pandas as pd


def current_time(format="%Y_%m_%d_%H_%M_%S"):
    return datetime.today().strftime(format)


def current_date():
    return datetime.today().strftime("%Y-%m-%d")


def any_datetime_to_utc(cst_timestamp_str, cst_time_format="%Y-%m-%d %H:%M:%S %Z"):
    any_dt = datetime.strptime(cst_timestamp_str, cst_time_format)

    # 创建UTC时区对象
    utc_zone = pytz.timezone('UTC')

    # 将任意时间转换为UTC时间
    utc_dt = any_dt.astimezone(utc_zone)

    # 返回UTC时间的字符串表示
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def datetime_to_utc(date_obj):
    # 创建UTC时区对象
    utc_zone = pytz.timezone('UTC')

    # 将任意时间转换为UTC时间
    utc_dt = date_obj.astimezone(utc_zone)

    # 返回UTC时间的字符串表示
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def timestamp_to_any_datetime(timestamp_ms, target_tz_str='Asia/Shanghai',
                              target_format_str="%Y-%m-%d %H:%M:%S.%f %Z"):
    """
    Convert a 13-digit timestamp (milliseconds since the epoch) to a time string in the target timezone.

    :param timestamp_ms: The 13-digit timestamp (int or str).
    :param target_tz_str: The target timezone string (e.g., 'Asia/Shanghai', 'Europe/Berlin').
    :param target_format_str:
    :return: A string representing the datetime in the target timezone.
    """
    # 将13位时间戳转换为秒（因为datetime模块默认使用秒）
    timestamp_s = timestamp_ms / 1000.0

    # 创建UTC时区对象
    utc_zone = pytz.timezone('UTC')

    # 将时间戳转换为UTC datetime对象
    utc_dt = datetime.utcfromtimestamp(timestamp_s).replace(tzinfo=utc_zone)

    # 获取目标时区对象
    target_tz = pytz.timezone(target_tz_str)

    # 将UTC时间转换为目标时区时间
    target_dt = utc_dt.astimezone(target_tz)

    # 格式化为目标时区的时间字符串
    time_str = target_dt.strftime(target_format_str)

    return time_str


def time_to_timestamp(df: pd.DataFrame, time_col_name: str):
    return pd.to_datetime(df[time_col_name], format="mixed").apply(lambda x: x.timestamp())


def add_time_to_timestamp(timestamp_str, days=0, hours=0, minutes=0, seconds=0, format_str='%Y-%m-%dT%H:%M:%SZ'):
    """
    在给定的时间戳字符串基础上增加5秒。
    TODO: CST并不总是表示中国时间，改为%S%z的方式

    :param timestamp_str: 时间戳字符串
    :param format_str: 时间戳字符串的格式
    :return: 增加5秒后的时间戳字符串
    """
    # 将字符串解析为datetime对象
    time_obj = datetime.strptime(timestamp_str, format_str)
    utc_datetime_obj = pytz.utc.localize(time_obj)

    # 在原始时间基础上加上5秒
    new_time_obj = utc_datetime_obj + timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)

    # 将新的datetime对象格式化回字符串
    new_timestamp_str = new_time_obj.strftime(format_str)

    return new_timestamp_str


def extract_cst_time_info(time_str, src_format_str="%Y-%m-%d %H:%M:%S %Z", target_format_str="%Y-%m-%d"):
    time_obj = datetime.strptime(time_str, src_format_str)
    return time_obj.strftime(target_format_str)


def time_diff(t1, t2, format_str="%Y-%m-%d %H:%M:%S %Z"):
    time_obj1 = datetime.strptime(t1, format_str)
    time_obj2 = datetime.strptime(t2, format_str)

    return (time_obj2 - time_obj1).total_seconds()


def split_time(start, end, format_str='%Y-%m-%d %H:%M:%S %Z', interval=60 * 60):
    """将时间戳按整点切分"""
    # 将字符串转换为datetime对象
    start_dt = datetime.strptime(start, format_str)
    end_dt = datetime.strptime(end, format_str)

    if (end_dt - start_dt).total_seconds() <= 0:
        return None

    if (end_dt - start_dt).total_seconds() <= interval:
        return [(timestamp_to_any_datetime(start_dt.timestamp() * 1000, target_format_str=format_str),
                 timestamp_to_any_datetime(end_dt.timestamp() * 1000, target_format_str=format_str))]

    # 确保开始时间是整点
    right_dt = start_dt + timedelta(hours=1)
    right_dt -= timedelta(seconds=right_dt.second, minutes=right_dt.minute, microseconds=right_dt.microsecond)
    # 生成整点时间戳列表
    hourly_timestamps = []
    left_dt = start_dt
    while right_dt < end_dt + timedelta(hours=1):
        if right_dt > end_dt:
            right_dt = end_dt
        hourly_timestamps.append((timestamp_to_any_datetime(left_dt.timestamp() * 1000, target_format_str=format_str),
                                  timestamp_to_any_datetime(right_dt.timestamp() * 1000, target_format_str=format_str)))
        left_dt = right_dt
        right_dt += timedelta(hours=1)

    return hourly_timestamps


def merge_time_interval(start_end_tuples, format_str='%Y-%m-%d %H:%M:%S.%f %Z',
                        target_format_str='%Y-%m-%d %H:%M:%S %Z', interval=1):
    """前提条件：对start_end_tuples按升序时间排序"""
    left_dt = datetime.strptime(start_end_tuples[0][0], format_str)
    left_dt -= timedelta(microseconds=left_dt.microsecond)
    right_dt = datetime.strptime(start_end_tuples[0][1], format_str)
    right_dt += timedelta(seconds=1) - timedelta(microseconds=right_dt.microsecond)

    dt_minutes_intervals = []
    for idx, start_end_tuple in enumerate(start_end_tuples):
        start_dt = datetime.strptime(start_end_tuple[0], format_str)
        end_dt = datetime.strptime(start_end_tuple[1], format_str)

        if left_dt > end_dt + timedelta(seconds=interval) or right_dt < start_dt - timedelta(seconds=interval):
            dt_minutes_intervals.append((left_dt, right_dt))
            left_dt = start_dt
            left_dt -= timedelta(microseconds=left_dt.microsecond)
            right_dt = end_dt
            right_dt += timedelta(seconds=1) - timedelta(microseconds=right_dt.microsecond)
        else:
            left_dt = min(start_dt, left_dt)
            left_dt -= timedelta(microseconds=left_dt.microsecond)
            right_dt = max(end_dt, right_dt)
            right_dt += timedelta(seconds=1) - timedelta(microseconds=right_dt.microsecond)

        if idx == len(start_end_tuples) - 1:
            dt_minutes_intervals.append((left_dt, right_dt))

    minutes_intervals = []
    for dt_minutes_interval in dt_minutes_intervals:
        left_dt, right_dt = dt_minutes_interval
        left_time = timestamp_to_any_datetime(left_dt.timestamp() * 1000, target_format_str=target_format_str)
        right_time = timestamp_to_any_datetime(right_dt.timestamp() * 1000, target_format_str=target_format_str)
        minutes_intervals.append((left_time, right_time))
    return minutes_intervals


def get_second_sequence(start_time, end_time, format_str='%Y-%m-%d %H:%M:%S.%f %Z',
                        target_format_str='%Y-%m-%d %H:%M:%S %Z'):
    left_dt = datetime.strptime(start_time, format_str)
    left_dt -= timedelta(microseconds=left_dt.microsecond)
    right_dt = datetime.strptime(end_time, format_str)
    right_dt += timedelta(seconds=1) - timedelta(microseconds=right_dt.microsecond)
    seconds_lst = []
    while left_dt <= right_dt:
        left_time = datetime_to_utc(left_dt)
        seconds_lst.append(left_time)
        left_dt += timedelta(seconds=1)

    return seconds_lst


def get_continuous_seconds(start_end_tuples, format_str='%Y-%m-%d %H:%M:%S.%f %Z',
                       target_format_str='%Y-%m-%d %H:%M:%S %Z'):
    seconds_lst = []
    for start_end_tuple in start_end_tuples:
        seconds_lst.extend(get_second_sequence(start_end_tuple[0], start_end_tuple[1], format_str, target_format_str))

    return pd.DataFrame(seconds_lst, columns=["time_for_join"]).drop_duplicates("time_for_join")

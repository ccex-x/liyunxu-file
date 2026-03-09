# import os
# import logging
# import pandas as pd
# from data_export.utils import db_utils
# BASE_DIR = os.path.join(os.getcwd(), "total_data")
# def download(server_ip,start_date,start_time,end_date,end_time, output_dir=BASE_DIR):
#     logger = logging.getLogger(__name__)
#     logging.basicConfig(level=logging.INFO)
#    # logger.info(f"数据将导出到目录：{output_dir}")
#
#     def get_wind_data(server_ip,start_date,start_time,end_date,end_time):
#         influxdb = db_utils.InfluxDB(host=server_ip)
#         query = (
#             f"""SELECT * FROM "wind" """
#             f"""WHERE time >= '{start_date} {start_time}' AND time <= '{end_date} {end_time}'"""
#         )
#         return influxdb.query(query)
#
#     result = get_wind_data(server_ip, start_date,start_time,end_date,end_time)
#
#     # ✅ 判断是否为空 DataFrame
#     if result is None or result.empty:
#         logger.warning("风雨数据表导出失败，未查询到 wind 数据")
#         return
#
#     df = result
#
#     filename = f"wind_data_{start_date}_to_{end_date}.csv"
#     output_path = os.path.join(output_dir, filename)
#
#     df.to_csv(output_path, index=False)
#     logger.info(f"风雨数据导出成功：{output_path}")
import os
import logging
import pandas as pd
from datetime import datetime, timedelta
from data_export.utils import db_utils

BASE_DIR = os.path.join(os.getcwd(), "total_data")

def download(server_ip, start_date, start_time, end_date, end_time, output_dir=BASE_DIR):
    logger = logging.getLogger(__name__)
    logging.basicConfig(level=logging.INFO)

    def to_utc(date_str, time_str):
        """将本地时间（UTC+8）转换为UTC时间字符串"""
        local_dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")
        utc_dt = local_dt - timedelta(hours=8)
        return utc_dt.strftime("%Y-%m-%d %H:%M:%S")

    def get_wind_data(server_ip, start_date, start_time, end_date, end_time):
        influxdb = db_utils.InfluxDB(host=server_ip)

        # ✅ 转换为 UTC 时间
        utc_start = to_utc(start_date, start_time)
        utc_end = to_utc(end_date, end_time)

        query = (
            f"""SELECT * FROM "wind" """
            f"""WHERE time >= '{utc_start}' AND time <= '{utc_end}'"""
        )
        return influxdb.query(query)

    result = get_wind_data(server_ip, start_date, start_time, end_date, end_time)

    # ✅ 判断是否为空 DataFrame
    if result is None or result.empty:
        logger.warning("风雨数据表导出失败，未查询到 wind 数据")
        return

    df = result

    filename = f"wind_data_{start_date}_to_{end_date}.csv"
    output_path = os.path.join(output_dir, filename)

    df.to_csv(output_path, index=False)
    logger.info(f"风雨数据导出成功：{output_path}")

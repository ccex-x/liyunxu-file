import os
import logging
import pandas as pd
from datetime import datetime, timedelta
import asyncio
from data_export.utils import db_utils

# ================== 从UID提取时间信息（修正为UTC时间） ==================
def extract_time_from_uid(uid):
    """
    从UID中提取时间信息
    格式: 1759373998943_1759374001276_192.168.16.73_2_2
    前两个字段是UTC时间戳(毫秒)
    """
    try:
        parts = uid.split('_')
        if len(parts) >= 2:
            start_ts = int(parts[0])
            end_ts = int(parts[1])

            start_utc = datetime.utcfromtimestamp(start_ts / 1000)
            end_utc = datetime.utcfromtimestamp(end_ts / 1000)

            start_beijing = start_utc + timedelta(hours=8)
            end_beijing = end_utc + timedelta(hours=8)

            return start_utc, end_utc, start_beijing, end_beijing
    except Exception as e:
        logging.error(f"解析UID时间失败: {uid}, 错误: {e}")

    return None, None, None, None

# ================== 从UID提取IP ==================
def extract_ip_from_uid(uid):
    """
    从 UID 中提取 IP
    格式: 1759373998943_1759374001276_192.168.16.73_2_2
    """
    try:
        parts = uid.split('_')
        if len(parts) >= 3:
            return parts[2]
    except Exception as e:
        logging.error(f"解析 UID IP 失败: {uid}, 错误: {e}")
    return None

# ================== 异步处理单个IP ==================
async def process_ip_data_async(ip, alarm_uids, uid_alarm_map, current_date, output_dir, influxdb, logger, semaphore):
    """异步处理单个传感器 IP 数据"""
    async with semaphore:
        try:
            # 从UID中提取时间区间
            intervals = []
            for uid in alarm_uids:
                start_utc, end_utc, start_beijing, end_beijing = extract_time_from_uid(uid)
                if start_utc and end_utc:
                    intervals.append((start_utc, end_utc, start_beijing, end_beijing, uid))

            if not intervals:
                logger.warning(f"传感器 {ip} 没有有效的时间区间")
                return

            logger.info(f"传感器 {ip} 共有 {len(intervals)} 个时间区间需要下载")

            # 为当前传感器创建专属目录
            date_dir = os.path.join(output_dir, "./total_data/sensor_data", current_date)
            sensor_dir = os.path.join(date_dir, f"sensor_{ip.replace('.', '_')}")
            os.makedirs(sensor_dir, exist_ok=True)

            for start_utc, end_utc, start_beijing, end_beijing, uid in intervals:
                duration = end_utc - start_utc
                hours = duration.total_seconds() / 3600

                start_utc_str = start_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                end_utc_str = end_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

                table_name = f"Group_{ip.replace('.', '_')}"

                # 导出前统计
                count_query = f'SELECT COUNT(X1) FROM "{table_name}" WHERE time >= \'{start_utc_str}\' AND time < \'{end_utc_str}\''
                count_df = await asyncio.to_thread(influxdb.query, count_query)

                expected_rows = 0
                if count_df is not None and not count_df.empty:
                    numeric_cols = [c for c in count_df.columns if c.lower() != "time"]
                    if numeric_cols:
                        expected_rows = int(count_df[numeric_cols].iloc[0].min())

                # 实际数据导出
                influx_query = f'SELECT * FROM "{table_name}" WHERE time >= \'{start_utc_str}\' AND time < \'{end_utc_str}\''
                logger.info(
                    f"查询传感器 {ip} 时间段: UTC {start_utc} ~ {end_utc} (北京时间 {start_beijing} ~ {end_beijing}, 时长: {hours:.2f}小时)")
                df = await asyncio.to_thread(influxdb.query, influx_query)

                if df is None or df.empty:
                    logger.warning(f"传感器 {ip} 时间段 {start_utc} ~ {end_utc} 无数据 (预期 {expected_rows} 条)")
                    continue

                df['group_ip'] = ip
                df['start_time'] = start_beijing
                df['end_time'] = end_beijing

                # 加入报警信息
                alarm_info = uid_alarm_map.get(uid, {})
                df['alarm_method'] = alarm_info.get('alarm_method')
                df['original_alarm_text'] = alarm_info.get('original_alarm_text')
                df['alarm_text'] = alarm_info.get('alarm_text')
                df['camera_info'] = alarm_info.get('camera_info')

                if isinstance(df.index, pd.DatetimeIndex):
                    df = df.reset_index()

                sensor_filename = f"sensor_{ip.replace('.', '_')}_{start_utc.strftime('%H%M%S')}_{end_utc.strftime('%H%M%S')}.csv"
                output_path = os.path.join(sensor_dir, sensor_filename)

                df.to_csv(output_path, index=False)

                # 校验导出数据
                try:
                    exported_df = pd.read_csv(output_path)
                    actual_rows = len(exported_df)
                except Exception as e:
                    logger.error(f"读取导出文件失败 {output_path}: {e}")
                    continue

                if actual_rows == expected_rows:
                    logger.info(f"✅ 传感器 {ip} 数据完整: {actual_rows}/{expected_rows} 行, 已保存到 {output_path}")
                else:
                    logger.error(
                        f"⚠️ 传感器 {ip} 数据不一致: 导出 {actual_rows} 行, 预期 {expected_rows} 行, 文件 {output_path}")

        except Exception as e:
            logger.error(f"处理传感器 {ip} 出错: {e}")

# ================== 异步下载入口 ==================
async def download_async(server_ip, start_date, end_date, output_dir="/tmp", max_concurrent=10):
    logger = logging.getLogger(__name__)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')

    influxdb = db_utils.InfluxDB(host=server_ip, username='admin', password='admin', port=8086)

    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")
    delta = end_dt - start_dt

    semaphore = asyncio.Semaphore(max_concurrent)

    for day in range(delta.days + 1):
        current_date = (start_dt + timedelta(days=day)).strftime("%Y-%m-%d")
        alarm_filename = f"alarm_table_{current_date}.xlsx"
        alarm_path = os.path.join(output_dir, "./total_data/alarm_data", alarm_filename)

        if not os.path.exists(alarm_path):
            logger.warning(f"⚠ 未找到报警文件: {alarm_path}，跳过该日")
            continue

        logger.info(f"📅 读取报警文件: {alarm_path}")
        alarm_df = pd.read_excel(alarm_path)

        if alarm_df.empty:
            logger.warning(f"🚫 当天({current_date})报警文件为空")
            continue

        # UID -> 报警信息映射，同时按 IP 分组
        uid_alarm_map = {}
        ip_alarm_uids = {}

        for _, row in alarm_df.iterrows():
            uid = row['uid']
            ip = extract_ip_from_uid(uid)
            if ip is None:
                continue

            # 如果 original_alarm_text 或 alarm_text 缺失，根据 alarm_type 填充默认值
            original_alarm_text = row.get('original_alarm_text')
            alarm_text = row.get('alarm_text')
            alarm_type = str(row.get('alarm_type', '')).strip()

            if not original_alarm_text or pd.isna(original_alarm_text):
                if alarm_type == "误报":
                    original_alarm_text = 9
                elif alarm_type == "车辆误报":
                    original_alarm_text = 18
                elif alarm_type == "风雨":
                    original_alarm_text = 10

            if not alarm_text or pd.isna(alarm_text):
                if alarm_type == "误报":
                    alarm_text = 9
                elif alarm_type == "车辆误报":
                    alarm_text = 18
                elif alarm_type == "风雨":
                    alarm_text = 10

            uid_alarm_map[uid] = {
                'alarm_method': row.get('alarm_method'),
                'original_alarm_text': original_alarm_text,
                'alarm_text': alarm_text,
                'camera_info': row.get('camera_info')
            }

            ip_alarm_uids.setdefault(ip, []).append(uid)

        if not ip_alarm_uids:
            logger.warning(f"🚫 当天({current_date})无有效报警记录")
            continue

        # 创建任务并发下载
        tasks = [
            process_ip_data_async(ip, alarm_uids, uid_alarm_map, current_date, output_dir, influxdb, logger, semaphore)
            for ip, alarm_uids in ip_alarm_uids.items()
        ]

        await asyncio.gather(*tasks)

# ================== 对外同步接口 ==================
def download(server_ip, start_date, end_date, output_dir="/tmp"):
    asyncio.run(download_async(server_ip, start_date, end_date, output_dir))

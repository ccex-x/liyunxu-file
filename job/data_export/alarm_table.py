import os
import logging
from pathlib import Path
import pandas as pd
from multiprocessing import cpu_count

from data_export.utils.db_utils import Mysql  # 你已有的模块

BASE_DIR = os.path.join(os.getcwd(), "total_data")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _transform_algo_alarm(df: pd.DataFrame) -> pd.DataFrame:
    """对 yd_algo_alarm_data 表做格式转换"""
    # 确保关键列存在
    required_cols = [
        'group_ip', 'CAN', 'sensorNo', 'start_time', 'end_time',
        'alarm_type', 'prediction', 'created_time', 'zone_id',
        'zone_name', 'id', 'alarm_time'
    ]
    for col in required_cols:
        if col not in df.columns:
            df[col] = None

    # 转换时间字段
    df['start_time'] = pd.to_datetime(df['start_time'], errors='coerce')
    df['end_time'] = pd.to_datetime(df['end_time'], errors='coerce')
    df['alarm_time'] = pd.to_datetime(df['alarm_time'], errors='coerce')

    # 构造 uid
    df['uid'] = (
        (df['start_time'].astype('int64') // 10**6).astype(str) + "_" +
        (df['end_time'].astype('int64') // 10**6).astype(str) + "_" +
        df['group_ip'].astype(str) + "_" +
        df['CAN'].astype(str) + "_" +
        df['sensorNo'].astype(str)
    )

    # 构造 equipment_name（取 IP 最后两段）
    def _get_ip_suffix(ip):
        try:
            parts = str(ip).split('.')
            return "_".join(parts[-2:]) if len(parts) >= 2 else ip
        except Exception:
            return ip

    df['equipment_name'] = (
        df['group_ip'].apply(_get_ip_suffix) + "_" +
        df['CAN'].astype(str) + "_" +
        df['sensorNo'].astype(str)
    )

    # alarm_method 全部赋值为 1
    df['alarm_method'] = 1

    # alarm_type 转换
    df['alarm_type'] = df['alarm_type'].replace({
        9: '误报',
        18: '车辆误报',
        10: '风雨'
    })

    # 仅保留指定列并重新排序
    cols = [
        'uid',
        'equipment_name',
        'alarm_time',
        'alarm_method',
        'alarm_type',
        'created_time',
        'zone_name',
        'id',
        'zone_id',
        'prediction'
    ]
    df = df[cols]

    return df


def download(server_ip, start_date, start_time, end_date, end_time,
             output_dir=BASE_DIR, chunk_size=1_000_000):
    """
    高性能多进程按天导出报警数据为 Excel 文件
    仅输出合并后的每日 alarm_table_日期.xlsx
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    try:
        mysql = Mysql(host=server_ip)

        # 1. 拉取 vibration_sensor_alarm
        alarm_df = mysql.query(
            f"""
            SELECT * FROM vibration_sensor_alarm
            WHERE alarm_time BETWEEN '{start_date} {start_time}' AND '{end_date} {end_time}'
            AND alarm_type NOT IN ('离线报警', '开盖报警')
            """
        )

        # 2. 拉取 yd_algo_alarm_data 并转换格式
        filter_df = mysql.query(
            f"""
            SELECT * FROM yd_algo_alarm_data
            WHERE alarm_time BETWEEN '{start_date} {start_time}' AND '{end_date} {end_time}'
            AND alarm_type NOT IN ('离线报警', '开盖报警')
            """
        )
        if filter_df is not None and not filter_df.empty:
            filter_df = _transform_algo_alarm(filter_df)

        if (alarm_df is None or alarm_df.empty) and (filter_df is None or filter_df.empty):
            logger.warning("无可导出的报警数据。")
            return None

        # 确保 alarm_time 字段可用于分组
        if alarm_df is not None and not alarm_df.empty:
            alarm_df['alarm_time'] = pd.to_datetime(alarm_df['alarm_time'], errors='coerce')
        if filter_df is not None and not filter_df.empty:
            filter_df['alarm_time'] = pd.to_datetime(filter_df['alarm_time'], errors='coerce')

        # 合并为一个 DataFrame，并对齐列
        combined_df = pd.concat([alarm_df, filter_df], ignore_index=True, sort=True)

        # 按日期分组导出
        grouped = [(date, group.copy()) for date, group in combined_df.groupby(combined_df['alarm_time'].dt.date)]

        if not grouped:
            logger.warning("未生成任何有效分组。")
            return None

        exported_files = []
        for date, group in grouped:
            filename = output_path / f"alarm_table_{date}.xlsx"
            try:
                with pd.ExcelWriter(filename, engine='openpyxl') as writer:
                    for i in range(0, len(group), chunk_size):
                        chunk = group.iloc[i:i + chunk_size]
                        sheet_name = f"part{i // chunk_size + 1}"[:31]
                        chunk.to_excel(writer, index=False, sheet_name=sheet_name)
                exported_files.append(str(filename))
                logger.info(f"✅ 导出成功: {filename}")
            except Exception as e:
                logger.error(f"{date} 导出失败: {e}")

        return exported_files

    except Exception as e:
        logger.error(f"报警数据导出失败: {e}")
        return None

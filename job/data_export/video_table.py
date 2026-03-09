import os
import pandas as pd
import logging
import platform
import tempfile
from data_export.utils import db_utils

def download(server_ip, start_date, end_date, output_dir="/tmp"):
    logger = logging.getLogger(__name__)
    logging.basicConfig(level=logging.INFO)
    #logger.info(f"数据将导出到目录：{output_dir}")

    def get_alarm_data(server_ip, start_date, end_date):
        mysql = db_utils.Mysql(host=server_ip)
        sql = (
            f"SELECT * FROM vibration_sensor_alarm "
            f"WHERE alarm_time BETWEEN '{start_date} 00:00:00' AND '{end_date} 23:59:59'"
        )
        return mysql.query(sql)

    def video_table_download(server_ip, start_date, end_date, output_dir="./video_table"):
        alarm_df = get_alarm_data(server_ip, start_date, end_date)

        if alarm_df is None or alarm_df.empty:
            logger.warning("视频绑定关系数据下载失败，报警数据为空!")
            return

        # 提取摄像机 code（每条记录可能有多个；隔开，格式：名称;设备ID;摄像机Code）
        def extract_codes(info_str):
            if not isinstance(info_str, str):
                return []
            codes = []
            try:
                # 按 ';' 分割每个摄像机信息
                parts = info_str.split(';')
                for part in parts:
                    # 按 ',' 分割每个部分并提取设备ID（即第二个字段）
                    sub_parts = part.split(',')
                    if len(sub_parts) >= 2:
                        # 提取设备ID作为摄像机的 code
                        code = str(sub_parts[1].strip())  # 确保code为字符串类型
                        if code:
                            codes.append(code)
            except Exception as e:
                logger.error(f"解析camera_info时出错：{e}")
            return codes

        alarm_df['camera_codes'] = alarm_df['camera_info'].apply(extract_codes)

        # 获取所有唯一摄像机 code
        all_camera_codes = set()
        alarm_df['camera_codes'].apply(lambda codes: all_camera_codes.update(codes))

        # 查询摄像机 Id 信息
        if all_camera_codes:
            code_list_str = ",".join([f"'{code}'" for code in all_camera_codes])
            mysql = db_utils.Mysql(host=server_ip)
            sql = f"SELECT code, nvr_id FROM camera WHERE code IN ({code_list_str})"
            camera_df = mysql.query(sql)
        else:
            camera_df = pd.DataFrame(columns=['code', 'nvr_id'])

        code_to_ip = dict(zip(camera_df['code'], camera_df['nvr_id']))

        # 根据 camera_codes 匹配 id
        def map_codes_to_ips(code_list):
            ip_list = [code_to_ip.get(code) for code in code_list if code in code_to_ip]
            return ",".join(ip_list) if ip_list else None

        alarm_df['camera_nvr_id'] = alarm_df['camera_codes'].apply(map_codes_to_ips)

        # 确保 camera_codes 列为字符串类型
        alarm_df['camera_codes'] = alarm_df['camera_codes'].apply(
            lambda x: ",".join(map(str, x)) if isinstance(x, list) else str(x))

        # 显式转换 camera_codes 列为字符串类型
        alarm_df['camera_codes'] = alarm_df['camera_codes'].astype(str)

        alarm_df = alarm_df.drop(columns=['camera_codes'], errors='ignore')

        # 创建输出目录
        os.makedirs(output_dir, exist_ok=True)
        output_path = os.path.join(output_dir, f'merged_alarm_camera_{start_date}_to_{end_date}.csv')

        try:
            alarm_df.to_csv(output_path, index=False, encoding='utf-8-sig')
            logger.info(f"视频绑定关系数据下载成功，已导出至：{output_path}")
        except PermissionError as e:
            logger.error(f"视频绑定关系数据下载失败,写入文件失败权限不足：{output_path}")
            raise e

    # 执行导出流程
    video_table_download(server_ip, start_date, end_date, output_dir)
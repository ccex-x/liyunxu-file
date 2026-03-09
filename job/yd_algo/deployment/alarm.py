import functools
from datetime import datetime

import pandas as pd
import numpy as np
from loguru import logger

from yd_algo.deployment import config_center
from yd_algo.utils.decorator import metric_time, timeit
from yd_algo.utils.time import time_to_timestamp, datetime_to_utc


def sound_apply(x):
    # 非入侵类型，不调用声光报警设备
    if x["alarm_type"] in {11, 17}:
        config_center.request_class.sound_report(x["group_ip"], x["CAN"])


@metric_time
def sound_func(alarm_data):
    alarm_data[["group_ip", "CAN", "alarm_type"]].drop_duplicates().apply(sound_apply, axis=1)


@metric_time
def led_func(alarm_data):
    alarm_data.groupby("group_ip")[["group_ip", "CAN", "sensorNo"]].apply(
        lambda y: config_center.request_class.led_report(
            data=y[["CAN", "sensorNo"]].to_dict(orient="records"), group_ip=y.iloc[0]["group_ip"]
        ))


@metric_time
def video_query(group_ip, start_timestamp, end_timestamp):
    start_time = pd.to_datetime(int(start_timestamp), unit='ms', utc=True
                                ).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M:%S')
    end_time = pd.to_datetime(int(end_timestamp), unit='ms', utc=True
                              ).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M:%S')
    # AND ea.alarm_time BETWEEN '2025-04-23 09:33:00' AND '2025-04-23 10:35:00'
    # 摄像头在线状态是0
    sql_cmd = f"""
                SELECT 
                  vs.ip group_ip, vs.can_code CAN, vs.code sensorNo, 
                  CASE WHEN MAX(de.camera_id) IS NULL THEN 0 ELSE 1 END AS bind,
                  MAX(CASE WHEN camera.status = 0 THEN 1 ELSE 0 END) AS status,
                  MAX(CASE WHEN ea.alarm_type = 'ENTRY_AREA' THEN 1 ELSE 0 END) AS is_person,
                  MAX(CASE WHEN ea.alarm_type = 'VEHICLE_PASS' THEN 1 ELSE 0 END) AS is_car
                FROM vibration_sensor vs
                 LEFT JOIN camera_equipment de 
                  ON vs.id = de.equipment_id
                  AND de.equipment_type = 8
                 LEFT JOIN camera
                  ON de.camera_id = camera.id
                LEFT JOIN external_alarm ea 
                  ON de.camera_id = ea.device_code
                  AND ea.device_type = 'CAMERA'
                  AND ea.alarm_time BETWEEN '{start_time}' AND '{end_time}'
                where vs.ip = '{group_ip}'
                GROUP BY vs.ip, vs.can_code, vs.code
                """

    query_result = config_center.verify_mysql.query(sql_cmd)
    query_result["start_timestamp"] = start_time
    query_result["end_timestamp"] = end_time

    config_center.alarm_logger.info(query_result.to_json(orient='records', lines=False))
    logger.debug(f"""video_query_sql: {sql_cmd}""")
    return query_result


@metric_time
def radar_query(group_ip, start_timestamp, end_timestamp):
    start_time = pd.to_datetime(int(start_timestamp), unit='ms', utc=True
                                ).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M:%S')
    end_time = pd.to_datetime(int(end_timestamp), unit='ms', utc=True
                              ).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M:%S')
    # AND ea.alarm_time BETWEEN '2025-04-23 09:33:00' AND '2025-04-23 10:35:00'
    sql_cmd = f"""
                SELECT
                    vs.ip group_ip, vs.can_code CAN, vs.code sensorNo, 
                  CASE WHEN MAX(de.radar_id) IS NULL THEN 0 ELSE 1 END AS bind,
                  MAX(CASE WHEN radar.status = 1 THEN 1 ELSE 0 END) AS status,
                  MAX(CASE WHEN ea.alarm_type = 'ENTRY_AREA' THEN 1 ELSE 0 END) AS is_person,
                  MAX(CASE WHEN ea.alarm_type = 'VEHICLE_PASS' THEN 1 ELSE 0 END) AS is_car
                FROM vibration_sensor vs
                 LEFT JOIN radar_equipment de 
                  ON vs.id = de.equipment_id
                  AND de.equipment_type = 8
                 LEFT JOIN radar 
                  ON de.radar_id = radar.id
                LEFT JOIN external_alarm ea 
                  ON de.radar_id = ea.device_code
                  AND ea.device_type = 'RADAR'
                  AND ea.alarm_time BETWEEN '{start_time}' AND '{end_time}'
                where vs.ip = '{group_ip}'
                GROUP BY vs.ip, vs.can_code, vs.code
            """

    # 加入超时处理，避免融合时间太长
    query_result = config_center.verify_mysql.query(sql_cmd)
    query_result["start_timestamp"] = start_time
    query_result["end_timestamp"] = end_time

    config_center.alarm_logger.info(query_result.to_json(orient='records', lines=False))
    logger.debug(f"""radar_query_sql: {sql_cmd}""")
    return query_result


@metric_time
def handle_prediction(device_ids, predictions):
    """
    处理预测结果，包括异常检测和报警处理。"""
    if predictions.empty:
        logger.warning("预测结果为空。")
        return pd.DataFrame()

    cols = device_ids + ["timestamp_min", "timestamp_max", "prediction"]

    return predictions.query(config_center.config_parser.alarm_query_expression)[cols]


def msg_func(x):
    logger.error(f"检测到异常："
                 f"group_ip: {x['group_ip']}, CAN: {x['CAN']}, sensorNo: {x['sensorNo']}, "
                 f"prediction: {x['prediction']}, alarm_type: {x['alarm_type']}")
    return {"equipmentType": 8, "status": 2, "no": x["sensorNo"],
            "uid": f"{x['timestamp_min']}_{x['timestamp_max']}_{x['group_ip']}_{x['CAN']}_{x['sensorNo']}",
            "alarmType": x['alarm_type']}


def alarm_report_func(x, timestamp):
    group_ip = x['group_ip']
    can = x['CAN']

    logger.info(f"开始上报{group_ip}, {can}的报警数据")
    data = {"group_ip_port": group_ip, "canNo": can, "typeName": "报警", "type": 1,
            "msgList": x["msg_lst"], "timeStamp": int(timestamp)}
    config_center.request_class.alarm_report(data)
    logger.info(f"完成{group_ip}, {can}报警数据的上报处理")


@metric_time
def fengyu_check(end_timestamp):
    if not config_center.enable_fengyu:
        return False
    start_timestamp = end_timestamp - config_center.fengyu_interval*1000
    start_check_time = datetime_to_utc(pd.to_datetime(start_timestamp, unit='ms', utc=True))
    end_check_time = datetime_to_utc(pd.to_datetime(end_timestamp, unit='ms', utc=True))

    fengyu = False
    try:
        query_cmd = f"SELECT totalRain, speed FROM \"wind\" " \
                    f"WHERE time >= '{start_check_time}' and time < '{end_check_time}'"
        fengyu_data = config_center.influxdb.query(query_cmd)
        if not fengyu_data.empty:
            fengyu_data.loc[:, "totalRain"] = fengyu_data["totalRain"].str.replace(r'[^0-9.]',
                                                                                   '', regex=True).astype(float)
            fengyu_data["timestamp"] = time_to_timestamp(fengyu_data, "time")
            fengyu_data.loc[:, "speed"] = fengyu_data["speed"].astype(float)
            fengyu_data.loc[:, "totalRain"] = fengyu_data["totalRain"].astype(float)
            fengyu_data.drop(columns="time", inplace=True)
        speed_mean = fengyu_data["speed"].mean()
        rain_range = fengyu_data["totalRain"].max() - fengyu_data["totalRain"].min()
        # 近5秒风速均值>3, 雨量增幅>1
        if speed_mean > config_center.wind_speed or rain_range > config_center.rain_diff:
            fengyu = True
    except Exception as e:
        logger.warning(f"风雨数据融合异常：{e}")

    return fengyu


@metric_time
def edge_alarm(alarm_data):
    sound_func(alarm_data)
    led_func(alarm_data)


def revise_alarm_type(x, fengyu):
    if x["bind"] == 0 or np.isnan(x["bind"]) or x["status"] == 0:
        return x["alarm_type"]

    # 只在视频或雷达识别到有人或无人有车、传感器报警类型不是误报或磁力计异常，就融合校验
    if x["is_person"] == 1 or x["is_car"] == 1 and x["alarm_type"] not in config_center.pass_alarm_types:
        revised_alarm_text = 11
    elif x["alarm_type"] in config_center.pass_alarm_types:
        revised_alarm_text = x["alarm_type"]
    elif fengyu:
        revised_alarm_text = 10
    else:
        revised_alarm_text = 17 if x["alarm_type"] not in config_center.pass_alarm_types else x["alarm_type"]

    return revised_alarm_text


@metric_time
def alarm(alarm_data):
    # 没有开启融合时，直接返回模型的预测结果: 10,18,20
    alarm_data["alarm_type"] = alarm_data["prediction"].apply(lambda x: 11 if x in {17, 19, 11} else x)

    # 由于雷达在线状态或视频在线状态有延迟，因此往前推N秒进行融合
    start_timestamp = alarm_data["timestamp_min"].min() - config_center.device_latency * 1000
    end_timestamp = alarm_data["timestamp_max"].max()
    if config_center.enable_mix and config_center.enable_device:
        fengyu = fengyu_check(end_timestamp)
        _group_ip = alarm_data["group_ip"][alarm_data.index[0]]  # 要求这批数据都是来自同一个一体机
        device_result = None
        # TODO: 视频或雷达融合时间原则上采用与一体机时间一致的时间，若不一致，则采用服务器时间
        if config_center.mix_device == "video":
            device_result = video_query(_group_ip, start_timestamp, end_timestamp)
            logger.info(f"video_query('{_group_ip}', '{start_timestamp}', '{end_timestamp}')")
        elif config_center.mix_device == "radar":
            device_result = radar_query(_group_ip, start_timestamp, end_timestamp)
            logger.info(f"radar_query('{_group_ip}', '{start_timestamp}', '{end_timestamp}')")
        else:
            logger.error(f"wrong device: {config_center.mix_device}")

        if device_result is not None and not device_result.empty:
            alarm_data = pd.merge(alarm_data, device_result, on=config_center.device_ids, how="left")
            alarm_data["alarm_type"] = alarm_data[
                ["bind", "is_person", "is_car", "alarm_type", "status"]
            ].apply(functools.partial(revise_alarm_type, fengyu=fengyu), axis=1)
        else:
            logger.info(f"人车识别数据查询为空，不做融合")

    alarm_data["msg"] = alarm_data[
        ["group_ip", "CAN", "sensorNo", "timestamp_min", "timestamp_max", "alarm_type", "prediction"]
    ].apply(msg_func, axis=1)
    alarm_msg = alarm_data.groupby(["group_ip", "CAN"])["msg"].agg(list).reset_index(name="msg_lst")
    with timeit("报警信息上报"):
        # 上报时间继续按原来的传感器数据时间，理由是推理延迟可能会影响到报警数据的过滤
        alarm_msg.apply(functools.partial(alarm_report_func, timestamp=end_timestamp), axis=1)


def mix_alarm(alarm_data):
    json_alarm_data = alarm_data.to_json()
    config_center.request_class.request_mix(json_alarm_data)

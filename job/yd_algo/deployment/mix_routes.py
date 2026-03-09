import traceback
from io import StringIO

from loguru import logger
from flask import Flask, request
import pandas as pd

from yd_algo.deployment import alarm, config_center
from yd_algo.utils.decorator import timeit, metric_time

app = Flask(__name__)


@metric_time
def process_sensor_data(sensor_data):
    sensor_data.drop_duplicates(inplace=True)
    sensor_data.dropna(inplace=True)
    # 筛选出没有任何-1值的行
    sensor_data = sensor_data[(sensor_data == -1).sum(axis=1) == 0].reset_index(drop=True)

    sensor_data.loc[:, 'sensorNo'] = sensor_data['sensorNo'].astype(int)
    sensor_data.loc[:, 'CAN'] = sensor_data['CAN'].astype(int)

    return {"sensor": sensor_data, "device_info": config_center.device_info}


@app.route('/')
@app.route('/index')
def index():
    """
    Test Get, Hello world.
    :return:
    """

    return "Hello, World!"


@app.route('/yd_algo/mix', methods=['POST'])
def alarm_mix():
    try:
        json_alarm_data = request.json
        alarm_data = pd.read_json(StringIO(json_alarm_data), convert_dates=False)
        logger.info(alarm_data.dtypes)
        with timeit("融合逻辑代码块"):
            alarm.alarm(alarm_data)

    except BaseException as e:
        msg = f"融合失败：{e}"
        logger.info(msg)
        return {"code": 300, "msg": msg}

    return {"code": 200, "msg": "融合成功"}


@app.route('/yd_algo/detect', methods=['POST'])
def detect():
    try:
        group_ip = request.json["group_ip"]
        sensor_data = config_center.request_class.request_sensor(group_ip)
        if sensor_data.empty:
            return {"code": 300, "msg": "传感器数据为空，异常检测失败"}

        sensor_data["group_ip"] = group_ip

        device_data = process_sensor_data(sensor_data)
        if device_data["sensor"].empty:
            logger.warning(sensor_data)
            return {"code": 300, "msg": f"{group_ip}传感器数据所有行均含有-1，全部被过滤掉了，请检查数据！"}

        predictions = config_center.strategy_manager.infer(device_data)
        alarm_data = alarm.handle_prediction(config_center.device_ids, predictions)
        if alarm_data.empty:
            msg = "传感器数据正常，未检测到入侵模式!"
            logger.debug(msg)
            return {"code": 200, "msg": msg}

        alarm.alarm(alarm_data)
        alarm.edge_alarm(alarm_data)

        rsp = {"code": 300, "msg": f"检测到{len(alarm_data)}条入侵记录!"}
    except Exception as e:
        traceback.print_exc()
        return {"code": 300, "msg": f"异常检测请求失败: {e}"}

    return rsp


@app.route('/yd_algo/infer', methods=['POST'])
def infer():
    try:
        sensor_data = pd.DataFrame(request.json["sensor_data"])

        device_data = process_sensor_data(sensor_data)
        if device_data["sensor"].empty:
            group_ip = sensor_data["group_ip"][sensor_data.index[0]]
            logger.warning(sensor_data)
            return {"code": 300, "msg": f"{group_ip}传感器数据所有行均含有-1，全部被过滤掉了，请检查数据！"}

        predictions = config_center.strategy_manager.infer(device_data)
        alarm_data = alarm.handle_prediction(config_center.device_ids, predictions)
        if alarm_data.empty:
            msg = "传感器数据正常，未检测到入侵模式!"
            logger.debug(msg)
            return {"code": 200, "msg": msg}

        alarm.alarm(alarm_data)
        alarm.edge_alarm(alarm_data)

        rsp = {"code": 300, "msg": f"检测到{len(alarm_data)}条入侵记录!"}
    except Exception as e:
        traceback.print_exc()
        return {"code": 300, "msg": f"异常检测请求失败: {e}"}

    return rsp

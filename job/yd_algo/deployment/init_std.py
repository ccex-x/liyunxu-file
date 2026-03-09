import requests

from loguru import logger

from yd_algo.deployment import config_center


def run(group_set):
    _exist_devices = set()
    for _group_ip in group_set:
        _device_info = config_center.mysql.query(f"select * from yd_algo_device_info where group_ip='{_group_ip}'")
        _sensor_data = config_center.influxdb.query(f"""select * from "Group_{"_".join(_group_ip.split("."))}" where time >= now()-5m""")
        if not _sensor_data.empty:
            _sensor_data = _sensor_data[(_sensor_data[config_center.axis_cols] == -1).sum(axis=1) == 0].reset_index(
                drop=True)
        if not _device_info.empty and _sensor_data.empty:
            logger.warning(f"设备{_group_ip}静止标准差已存在，忽略本次更新")
            _exist_devices.update({_group_ip})
        elif not _device_info.empty and not _sensor_data.empty:
            _device_info["CAN"] = _device_info["CAN"].astype(str)
            _device_info["sensorNo"] = _device_info["sensorNo"].astype(str)
            _sensor_data["CAN"] = _sensor_data["CAN"].astype(str)
            _sensor_data["sensorNo"] = _sensor_data["sensorNo"].astype(str)
            device_set1 = set(_device_info[["CAN", "sensorNo"]].drop_duplicates().to_records(index=False).tolist())
            device_set2 = set(_sensor_data[["CAN", "sensorNo"]].drop_duplicates().to_records(index=False).tolist())
            if len(device_set2 - device_set1) == 0:
                logger.warning(f"设备{_group_ip}静止标准差已存在，忽略本次更新")
                _exist_devices.update({_group_ip})
            else:
                logger.warning(f"一体机{_group_ip}数据库中的静止标准差设备与近5分钟传感器数据设备不一致：{device_set2-device_set1}，加入更新列表！")

    auto_init_std_config = config_center.config_parser.auto_init_std_config
    data = {}
    if auto_init_std_config is None:
        data = {
            "search_time": 30,
            "min_time": 20,
            "window_size": "3min",
            "min_samples": 120,
            "edge": "false"
        }
    else:
        for _key in auto_init_std_config.keys():
            if _key == "edge":
                edge = "true" if auto_init_std_config.get(_key) else "false"
                data[_key] = edge
            elif _key == "search_time":
                data[_key] = float(auto_init_std_config.get("search_time"))
            else:
                data[_key] = auto_init_std_config.get(_key)

    to_update_devices = group_set - _exist_devices
    if to_update_devices:
        logger.info(f"更新设备{to_update_devices}的静止标准差...")
    for _group_ip in to_update_devices:
        url = f"http://localhost:5000/yd_algo/auto_init_std"
        data["group_ip"] = _group_ip
        headers = {'Content-Type': 'application/json'}
        rsp = requests.post(url, json=data, headers=headers)
        if rsp.json().get("code") != 200:
            logger.error(rsp.json().get('msg'))
        else:
            msg = f"设备{_group_ip}静止标准差正在更新中: {rsp.json().get('task_status')}"
            logger.info(msg)

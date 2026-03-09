import pandas as pd

from loguru import logger

from yd_algo.deployment import config_center
from yd_algo.train import Trainer
from yd_algo.utils.time import timestamp_to_any_datetime


def get_data_by_sql_cmd(group_sql_cmds):
    data_lst = []
    for _group_ip, sql_cmd in group_sql_cmds:
        _raw_data = config_center.influxdb.query(sql_cmd)
        if _raw_data.empty:
            _msg = f"打标数据查询为空，请检查sql语句{sql_cmd}"
            logger.warning(_msg)
            continue
        try:
            for col in config_center.axis_cols:
                _raw_data[col] = _raw_data[col].astype(int)
            _raw_data["CAN"] = _raw_data["CAN"].astype(int)
            _raw_data["sensorNo"] = _raw_data["sensorNo"].astype(int)
        except Exception as e:
            _msg = f"打标数据查询为空: {e}，请检查sql语句{sql_cmd}"
            logger.warning(_msg)
            continue
        _raw_data["group_ip"] = _group_ip
        _raw_data["timestamp"] = pd.to_datetime(_raw_data["time"],
                                                format='mixed').apply(lambda x: x.timestamp() * 1000)
        data_lst.append(_raw_data)

    return pd.concat(data_lst, ignore_index=True)


def get_uid_data(uid_lst):
    uid_data = [uid.split("_") if len(uid.split("_")) == 5 else [0] + uid.split("_") for uid in uid_lst]

    columns = ["timestamp_min", "timestamp_max", "group_ip", "CAN", "sensorNo"]
    df = pd.DataFrame(uid_data, columns=columns)
    logger.info(df)
    df["group_table"] = df["group_ip"].apply(lambda x: f"Group_{'_'.join(x.split('.'))}")
    return df


def get_marked_label_data_by_uid(df):
    df = df.copy()
    df["timestamp_max"] = df["timestamp_max"].astype(int)
    df["timestamp_min"] = df[["timestamp_min", "timestamp_max"]].apply(
        lambda x: x["timestamp_max"] - 3 * 1000 if int(x["timestamp_min"]) == 0 else x["timestamp_min"], axis=1)
    df["timestamp_min"] = df["timestamp_min"].astype(int)
    df["utc_timestamp_max"] = df["timestamp_max"].apply(lambda x:
                                                        timestamp_to_any_datetime(x, "UTC", "%Y-%m-%dT%H:%M:%S.%fZ"))
    df["utc_timestamp_min"] = df["timestamp_min"].apply(lambda x:
                                                        timestamp_to_any_datetime(x, "UTC", "%Y-%m-%dT%H:%M:%S.%fZ"))
    df["group_sql_cmd"] = df.apply(lambda x: (x["group_ip"], f"""select * from "{x['group_table']}" where """
                                                             f"""CAN = '{x['CAN']}' and sensorNo = '{x['sensorNo']}' 
                                                             and """
                                                             f"""time <= '{x['utc_timestamp_max']}' and """
                                                             f"""time >= '{x['utc_timestamp_min']}'"""), axis=1)

    mark_label_data = get_data_by_sql_cmd(df["group_sql_cmd"].tolist())
    if mark_label_data.empty:
        raise Exception("人工打标数据查询为空！")

    return mark_label_data


def get_jingzhi_data(df):
    df = df.copy()
    df["group_table"] = df["group_ip"].apply(lambda x: f"Group_{'_'.join(x.split('.'))}")
    device_groups = df[config_center.device_ids + ["group_table"]].drop_duplicates()
    device_groups["group_sql_cmd"] = device_groups.apply(
        lambda x: (x['group_ip'], f"""select * from "{x['group_table']}" where """
                                  f"""CAN = '{x['CAN']}' and sensorNo = '{x['sensorNo']}' and """
                                  f"""time >= now() - 10m"""), axis=1)

    jingzhi_data = get_data_by_sql_cmd(device_groups["group_sql_cmd"].tolist())
    if jingzhi_data.empty:
        raise Exception("所打标的传感器最近10分钟内需确保处于静止状态！")
    return jingzhi_data


def process_train_data(model_name, mark_label_data, label, device_info):
    logger.info(f"开始处理人工打标的数据")
    trainer = Trainer(_data_dir=config_center.data_dir)

    fix_train = trainer.predict(model_name=model_name,
                                raw_data=mark_label_data,
                                device_info=device_info).query("predictions != 0")
    if fix_train.empty:
        raise Exception("提供的人工打标数据经处理后为空！")

    fix_train["label"] = label
    fix_train.drop(columns='predictions', inplace=True)

    logger.info(f"人工打标数据处理完成")
    return fix_train

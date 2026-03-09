import argparse
import os
from datetime import datetime

import numpy as np
from loguru import logger
import pandas as pd

from yd_algo.data_process.export_data import ExportData
from yd_algo.deployment import config_center
from yd_algo.utils.time import current_date, any_datetime_to_utc


def compute_sensor_std(jingzhi_data) -> pd.DataFrame:
    jingzhi_data = jingzhi_data[(jingzhi_data[config_center.axis_cols] == -1).sum(axis=1) == 0].reset_index(drop=True)
    sensor_std = jingzhi_data.groupby(by=config_center.device_ids).agg({
        "X1": ["std"],
        "X2": ["std"],
        "X3": ["std"],
        "Y1": ["std"],
        "Y2": ["std"],
        "Y3": ["std"],
        "Z1": ["std"],
        "Z2": ["std"],
        "Z3": ["std"],
    })
    sensor_std.columns = sensor_std.columns.to_flat_index()
    sensor_std.columns = ["_".join(col_tup) for col_tup in sensor_std.columns]
    sensor_std.reset_index(inplace=True)

    sensor_std['init_time'] = datetime.now()
    # 将静止标准差取值非常小的值设置为1，避免传感器报警过于灵敏
    sensor_std[sensor_std[[f"{col}_std" for col in config_center.axis_cols]] < 0.1] = 1
    return sensor_std


def compute_moving_std(normal_data, window_size="1min", min_samples=40) -> pd.DataFrame:
    """

    :param window_size:
    :param normal_data:
    :param min_samples: 每分钟至少达到40条数据量；
    :return:
    """
    normal_data = normal_data[(normal_data[config_center.axis_cols] == -1).sum(axis=1) == 0].reset_index(drop=True)
    normal_data["time_index"] = pd.to_datetime(normal_data["time"], format='mixed')
    normal_data.sort_values(by="time_index", ascending=True, inplace=True)
    normal_data.set_index("time_index", inplace=True)
    df_std = normal_data.groupby(["group_ip", "CAN", "sensorNo"],
                                 sort=False).rolling(window=window_size, min_periods=min_samples).agg({
        col: "std" for col in config_center.axis_cols
    }).groupby(["group_ip", "CAN", "sensorNo"], sort=False).agg({
        col: "mean" for col in config_center.axis_cols
    })
    # df_std[df_std[config_center.axis_cols] < 0.7] = 1
    thresh = 0.7
    df_std[config_center.axis_cols] = df_std[config_center.axis_cols].apply(
        lambda s: s.mask(s < thresh, np.maximum(1.0, s[s >= thresh].median()))
    )
    df_std.reset_index(inplace=True)
    df_std.dropna(inplace=True)
    df_std['init_time'] = datetime.now()
    df_std.rename(columns={col: f"{col}_std" for col in config_center.axis_cols}, inplace=True)
    return df_std


def get_device_info(marked_label_data_dir):
    def check_label(x):
        if 0 not in x["label_set"]:
            msg = f"设备{x[config_center.device_ids].values}需同时提供0与非0类型数据！仅提供了{x['label_set']}类型"
            logger.error(msg)
            raise Exception(msg)

    data_lst = [pd.read_csv(os.path.join(marked_label_data_dir, _fn))
                for _fn in os.listdir(marked_label_data_dir)
                if _fn.endswith(".csv")]
    msg = f"打标数据不能为空！"
    if len(data_lst) == 0:
        logger.error(msg)
        raise Exception(msg)
    device_data = pd.concat(data_lst, ignore_index=True)

    if device_data.empty:
        logger.error(msg)
        raise Exception(msg)

    device_label_group = device_data.groupby(config_center.device_ids).apply(
        lambda x: set(x["label"]), include_groups=False).reset_index(name="label_set")
    device_label_group.apply(check_label, axis=1)

    jingzhi_data = device_data.query("label == 0")

    return compute_sensor_std(jingzhi_data)


def get_device_info_by_sql(group_ip, start_time, end_time):
    utc_start_time = any_datetime_to_utc(start_time)
    utc_end_time = any_datetime_to_utc(end_time)
    table_name = "Group_" + group_ip.replace(".", "_").replace(".", "_")
    query_cmd = f""" SELECT * FROM "{table_name}" where time <= '{utc_end_time}' and time >= '{utc_start_time}'"""
    device_data = config_center.influxdb.query(query_cmd)
    if device_data.empty:
        return pd.DataFrame()

    device_data["group_ip"] = group_ip
    device_data.loc[:, 'sensorNo'] = device_data['sensorNo'].astype(int)
    device_data.loc[:, 'CAN'] = device_data['CAN'].astype(int)
    return compute_sensor_std(device_data)


def save_device_info_to_mysql(device_info, table_name):
    # 保存九轴设备方差数据到mysql数据库
    if device_info.empty:
        logger.warning(f"静止标准差数据为空，跳过更新")
        return

    group_ip_lst = list(set(device_info["group_ip"]))
    table_exists = not config_center.mysql.query(f"show tables like '{table_name}'").empty
    table_log = f"静止标准差表{table_name}{'' if table_exists else '不'}存在"
    logger.info(table_log)
    if table_exists:
        for _group_ip in group_ip_lst:
            _sql_cmd = f"DELETE FROM {table_name} where group_ip = '{_group_ip}'"
            logger.info(f"清除ip为{_group_ip}的一体机已存在的静止标准差数据, mysql: {config_center.mysql}")
            logger.info(_sql_cmd)
            config_center.mysql.delete(_sql_cmd)
        device_info.to_sql(name=table_name, con=config_center.mysql.engine, if_exists='append', index=False)
    else:
        logger.info(f"更新ip列表为{group_ip_lst}的一体机所有传感器的静止标准差数据")
        device_info.to_sql(name=table_name, con=config_center.mysql.engine, if_exists='replace', index=False)

    logger.info(f"静止标准差数据已更新完成")


def main(_group_ip_list, _start_time, _end_time, _marked_label_data_dir, _table_name='yd_algo_device_info'):
    # 首先导出静止数据
    logger.info(f"start_time: {_start_time}, end_time: {_end_time}")
    if _start_time is not None and _end_time is not None:
        export_data = ExportData()
        logger.info(f"清空打标数据目录{_marked_label_data_dir}")
        os.system(f"rm -rf {_marked_label_data_dir}")
        if _group_ip_list is None or len(_group_ip_list) == 0:
            _group_ip_list = config_center.mysql.query('select ip from group_controller where status = 0')[
                'ip'].tolist()
        query_lst = [[_start_time, _end_time, _group_ip, "", "", 0] for _group_ip in _group_ip_list]
        export_data.save_query_data(_query_list=query_lst)

    if not os.path.exists(_marked_label_data_dir):
        logger.error(f"未获取到传感器数据或静止数据打标目录创建失败")
        return
    # 然后从静止数据中提取传感器九轴方差
    device_info = get_device_info(_marked_label_data_dir)
    save_device_info_to_mysql(device_info, _table_name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Sensor Algorithm Training',
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-d', dest='data_dir', default=None)
    parser.add_argument('--start_time', dest='start_time', default=None)
    parser.add_argument('--end_time', dest='end_time', default=None)
    parser.add_argument('--group_ip', dest='group_ip', nargs='*')

    opts = parser.parse_args()
    config_center.init(mode="deploy", _data_dir=opts.data_dir, logger_prefix="data")
    main(opts.group_ip, opts.start_time, opts.end_time, config_center.config_parser.mark_label_dir)

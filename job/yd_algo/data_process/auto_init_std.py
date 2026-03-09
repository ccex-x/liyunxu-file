import itertools

import networkx as nx
import numpy as np
import pandas as pd
from loguru import logger

from yd_algo.deployment import config_center
from yd_algo.utils.math import compare_dist, compare_std


def get_split_indices(total_length, n):
    """
    根据列表长度和等分数n，获取均分后的索引范围列表。
    :param total_length: 列表的总长度
    :param n: 等分的份数
    :return: 每个等分部分的起始和结束索引列表
    """
    if n <= 0:
        raise ValueError("n必须是正整数")
    if n > total_length:
        raise ValueError("n不能大于列表的总长度")

    # 每个等分部分的平均长度
    avg_length = total_length // n
    # 剩余的部分
    remainder = total_length % n

    indices = []
    start = 0
    for i in range(n):
        # 如果还有剩余的部分，将剩余的部分分配到前面的等分中
        end = start + avg_length + (1 if i < remainder else 0)
        indices.append((start, end))
        start = end

    return indices


def get_jingzhi_from_raw_data(_group_data, n_split=5):
    _group_data["timestamp"] = pd.to_datetime(_group_data["time"], format='mixed').apply(lambda x: x.timestamp() * 1000)
    _group_data.sort_values(by="timestamp", ascending=True, inplace=True)
    _group_data.reset_index(drop=True, inplace=True)
    indices = get_split_indices(len(_group_data), n_split)
    pair_comb = [pair for pair in itertools.combinations(range(n_split), 2)]

    axis_names = ["X1", "X2"]
    connect_pairs = []
    for pair in pair_comb:
        data1_index = indices[pair[0]]
        data2_index = indices[pair[1]]
        data1 = _group_data[data1_index[0]:data1_index[1]]
        data2 = _group_data[data2_index[0]:data2_index[1]]

        deny_dist_lst = [compare_dist(data1[col], data2[col]) for col in axis_names]
        deny_std_lst = [compare_std(data1[col], data2[col]) for col in axis_names]
        logger.debug(f"deny_dist_lst: {deny_dist_lst}")
        logger.debug(f"deny_std_lst: {deny_std_lst}")
        # if not any(deny_dist_lst) and not any(deny_std_lst):
        if not any(deny_std_lst):
            connect_pairs.append((pair[0], pair[1]))

    G = nx.Graph()
    G.add_edges_from(connect_pairs)
    # max_clique: 最大全连接子图的节点集合即两两之间分布可以认为相同
    max_clique, _ = nx.max_weight_clique(G, weight=None)
    comb_data_lst = []
    for idx in max_clique:
        start_index, end_index = indices[idx]
        comb_data_lst.append(_group_data[start_index: end_index])
    comb_data = pd.concat(comb_data_lst, ignore_index=True)
    return comb_data


def auto_search_normal_data(sensor_data, window_size="1min", sigma=3, min_samples=40):
    df = sensor_data.copy()
    df["time_index"] = pd.to_datetime(df["time"], format='mixed')
    df.sort_values(by="time_index", ascending=True, inplace=True)
    df.set_index("time_index", inplace=True)

    df_std = df.groupby(["group_ip", "CAN", "sensorNo"], sort=False).rolling(window=window_size,
                                                                             min_periods=min_samples).agg({
        col: "std" for col in config_center.axis_cols
    }).groupby(["group_ip", "CAN", "sensorNo"], sort=False).agg({
        col: "min" for col in config_center.axis_cols
    })
    df_std.replace(0, 1, inplace=True)
    df_std.reset_index(inplace=True)

    df_mean = df.groupby(["group_ip", "CAN", "sensorNo"], sort=False).rolling(window=window_size,
                                                                              min_periods=min_samples).agg({
        col: "mean" for col in config_center.axis_cols
    })
    df_mean.reset_index(inplace=True)

    df_mean.rename(columns={col: f"{col}_mean" for col in config_center.axis_cols}, inplace=True)
    df_std.rename(columns={col: f"{col}_std" for col in config_center.axis_cols}, inplace=True)

    merge_mean = pd.merge(
        df, df_mean[config_center.device_ids + [f"{col}_mean" for col in config_center.axis_cols] + ["time_index"]],
        on=["group_ip", "CAN", "sensorNo", "time_index"], how="left")
    merge_df = pd.merge(merge_mean, df_std, on=["group_ip", "CAN", "sensorNo"], how="left")

    for col in config_center.axis_cols:
        merge_df[f"{col}_mean_amp"] = abs(merge_df[col] - merge_df[f"{col}_mean"]) / merge_df[f"{col}_std"]

    query_condition = " and ".join([f"{col}_mean_amp < {sigma}" for col in config_center.axis_cols])
    return merge_df.query(query_condition)[config_center.device_ids + config_center.axis_cols + ["time"]]


def compare_std_by_abs_dev(raw_std: pd.DataFrame, new_std: pd.DataFrame):
    if raw_std.empty:
        # 原始标准差为空，则更新
        return True
    group_ip = raw_std["group_ip"][raw_std.index[0]]
    raw_std["CAN"] = raw_std["CAN"].astype(str)
    raw_std["sensorNo"] = raw_std["sensorNo"].astype(str)
    new_std["CAN"] = new_std["CAN"].astype(str)
    new_std["sensorNo"] = new_std["sensorNo"].astype(str)
    device_set1 = set(raw_std[["CAN", "sensorNo"]].drop_duplicates().to_records(index=False).tolist())
    device_set2 = set(new_std[["CAN", "sensorNo"]].drop_duplicates().to_records(index=False).tolist())
    if len(device_set2 - device_set1) > 0:
        return True

    std_cols = [f"{col}_std" for col in config_center.axis_cols]
    raw_val = raw_std[std_cols].values
    new_val = new_std[std_cols].values

    abs_diff = raw_val - new_val
    rel_diff = abs_diff / raw_val

    if np.any(rel_diff > 2) or np.any(rel_diff < -0.5):
        return True

    logger.info(f"设备{group_ip}静止标准差变动幅度均在50%-200%之间，不更新")
    return False

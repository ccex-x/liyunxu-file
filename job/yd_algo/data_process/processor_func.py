import numpy as np
import pandas as pd

from yd_algo.data_process import feature_box
from yd_algo.deployment import config_center
from yd_algo.utils.decorator import metric_time, timeit
from yd_algo.utils.time import timestamp_to_any_datetime


@metric_time
def feature_catalog_v5(df, device_info=None, feature_map=None, feature_rename_map=None, mode="predict",
                       window_size="3s", min_periods=8):
    sensor_data = df["sensor"]
    device_info = df["device_info"] if device_info is None else device_info

    # (abs(a-a.mean)/std).mean
    merge_device_info = pd.merge(sensor_data, device_info, on=config_center.device_ids, how="inner")
    if merge_device_info.empty:
        _group_ip = sensor_data["group_ip"][sensor_data.index[0]]
        raise Exception(f"推理特征处理后为空, 请检查一体机{_group_ip}静止标准差数据是否未更新")

    # 设置sort=False，不对不同的分组排序（组内顺序不管sort如何取值都会保持原来的顺序）
    if mode == "predict":
        raw_cols = merge_device_info.columns.tolist()
        axis_cols = ["X1", "Y1", "Z1", "X2", "Y2", "Z2", "X3", "Y3", "Z3"]
        axis_std_cols = ["X1_std", "Y1_std", "Z1_std", "X2_std", "Y2_std", "Z2_std", "X3_std", "Y3_std", "Z3_std"]
        col_idx = [raw_cols.index(col) for col in ["timestamp"] + axis_cols + axis_std_cols]
        with timeit("np_array代码块"):
            features_df = merge_device_info.groupby(config_center.device_ids, sort=False)
            min_group_cnt = features_df.size().min()
            feature_group_arr_lst = []
            names = []
            for name, group in features_df:
                feature_group_arr_lst.append([group.values[:min_group_cnt]])
                names.append(name)
            feature_arr = np.concatenate(feature_group_arr_lst)
            feature_arr[:, :, col_idx[1:10]] /= feature_arr[:, :, col_idx[10:19]]
            feature_arr[:, :, col_idx[1:10]] -= feature_arr[:, :, col_idx[1:10]].mean(axis=1, keepdims=True)
            features_df = pd.DataFrame(names, columns=config_center.device_ids)
            features_df["timestamp_max"] = feature_arr[:, :, col_idx[0]].max(axis=1)
            features_df["timestamp_min"] = feature_arr[:, :, col_idx[0]].min(axis=1)
            features_df[axis_cols] = np.abs(feature_arr[:, :, col_idx[1:10]]).mean(axis=1)

        features_df.rename(columns={
            "X1": "X1_mean_abs_z_score",
            "Y1": "Y1_mean_abs_z_score",
            "Z1": "Z1_mean_abs_z_score",
            "X2": "X2_mean_abs_z_score",
            "Y2": "Y2_mean_abs_z_score",
            "Z2": "Z2_mean_abs_z_score",
            "X3": "X3_mean_abs_z_score",
            "Y3": "Y3_mean_abs_z_score",
            "Z3": "Z3_mean_abs_z_score",
        }, inplace=True)

    else:
        merge_device_info["X1_div_std"] = merge_device_info["X1"] / merge_device_info["X1_std"]
        merge_device_info["Y1_div_std"] = merge_device_info["Y1"] / merge_device_info["Y1_std"]
        merge_device_info["Z1_div_std"] = merge_device_info["Z1"] / merge_device_info["Z1_std"]
        merge_device_info["X2_div_std"] = merge_device_info["X2"] / merge_device_info["X2_std"]
        merge_device_info["Y2_div_std"] = merge_device_info["Y2"] / merge_device_info["Y2_std"]
        merge_device_info["Z2_div_std"] = merge_device_info["Z2"] / merge_device_info["Z2_std"]
        merge_device_info["X3_div_std"] = merge_device_info["X3"] / merge_device_info["X3_std"]
        merge_device_info["Y3_div_std"] = merge_device_info["Y3"] / merge_device_info["Y3_std"]
        merge_device_info["Z3_div_std"] = merge_device_info["Z3"] / merge_device_info["Z3_std"]
        merge_device_info.sort_values(by="timestamp", ascending=True, inplace=True)
        merge_device_info.reset_index(drop=True, inplace=True)
        merge_device_info["time_index"] = pd.to_datetime(merge_device_info["timestamp"], unit="ms")
        merge_device_info.set_index('time_index', inplace=True)
        features_df = merge_device_info.groupby(config_center.device_ids, sort=False
                                                ).rolling(window=window_size, min_periods=min_periods)

        features_df = features_df.agg({
            "timestamp": ["max", "min"],
            'X1_div_std': [feature_box.mean_abs_dev],
            'Y1_div_std': [feature_box.mean_abs_dev],
            'Z1_div_std': [feature_box.mean_abs_dev],
            'X2_div_std': [feature_box.mean_abs_dev],
            'Y2_div_std': [feature_box.mean_abs_dev],
            'Z2_div_std': [feature_box.mean_abs_dev],
            'X3_div_std': [feature_box.mean_abs_dev],
            'Y3_div_std': [feature_box.mean_abs_dev],
            'Z3_div_std': [feature_box.mean_abs_dev],
        }).dropna()  # 去掉滑动窗口操作没有满足window长度时聚合出的nan行

        features_df.columns = features_df.columns.to_flat_index()
        features_df.columns = ["_".join(col_tup) for col_tup in features_df.columns]
        features_df.reset_index(inplace=True)

        features_df["start_time"] = features_df["timestamp_min"].apply(lambda x: timestamp_to_any_datetime(x))
        features_df["end_time"] = features_df["timestamp_max"].apply(lambda x: timestamp_to_any_datetime(x))
        features_df.rename(columns={
            "X1_div_std_mean_abs_dev": "X1_mean_abs_z_score",
            "Y1_div_std_mean_abs_dev": "Y1_mean_abs_z_score",
            "Z1_div_std_mean_abs_dev": "Z1_mean_abs_z_score",
            "X2_div_std_mean_abs_dev": "X2_mean_abs_z_score",
            "Y2_div_std_mean_abs_dev": "Y2_mean_abs_z_score",
            "Z2_div_std_mean_abs_dev": "Z2_mean_abs_z_score",
            "X3_div_std_mean_abs_dev": "X3_mean_abs_z_score",
            "Y3_div_std_mean_abs_dev": "Y3_mean_abs_z_score",
            "Z3_div_std_mean_abs_dev": "Z3_mean_abs_z_score",
        }, inplace=True)

    return features_df


@metric_time
def feature_catalog_v7(df, device_info=None, feature_map=None, feature_rename_map=None,
                       mode="predict", window_size="3s", min_periods=8):
    sensor_data = df["sensor"]
    device_info = df["device_info"] if device_info is None else device_info

    merge_device_info = pd.merge(sensor_data, device_info, on=config_center.device_ids, how="inner")
    if merge_device_info.empty:
        _group_ip = sensor_data["group_ip"][sensor_data.index[0]]
        raise Exception(f"推理特征处理后为空, 请检查一体机{_group_ip}静止标准差数据是否未更新")

    if mode == "predict":
        for col in config_center.axis_cols:
            merge_device_info[col] = merge_device_info[col] / merge_device_info[f"{col}_std"]

        features_df = merge_device_info.groupby(config_center.device_ids, sort=False).agg(feature_map)

        features_df.dropna(inplace=True)  # 去掉滑动窗口操作没有满足window长度时聚合出的nan行
        features_df.columns = features_df.columns.to_flat_index()
        features_df.columns = ["_".join(col_tup) for col_tup in features_df.columns]
        features_df.reset_index(inplace=True)

        features_df.rename(columns=feature_rename_map, inplace=True)
    else:
        merge_device_info.sort_values(by="timestamp", ascending=True, inplace=True)
        merge_device_info.reset_index(drop=True, inplace=True)
        merge_device_info["time_index"] = pd.to_datetime(merge_device_info["timestamp"], unit="ms")
        merge_device_info.set_index('time_index', inplace=True)

        for col in config_center.axis_cols:
            merge_device_info[col] = merge_device_info[col] / merge_device_info[f"{col}_std"]

        features_df = merge_device_info.groupby(config_center.device_ids, sort=False).rolling(
            window=window_size, min_periods=min_periods).agg(feature_map)

        features_df.dropna(inplace=True)  # 去掉滑动窗口操作没有满足window长度时聚合出的nan行
        features_df.columns = features_df.columns.to_flat_index()
        features_df.columns = ["_".join(col_tup) for col_tup in features_df.columns]
        features_df.reset_index(inplace=True)

        features_df.rename(columns=feature_rename_map, inplace=True)

    return features_df

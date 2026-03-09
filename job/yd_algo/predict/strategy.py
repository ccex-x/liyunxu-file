import os
import pickle

from loguru import logger
import pandas as pd

from yd_algo.data_process.processor_func import feature_catalog_v5
from yd_algo.deployment import config_center
from yd_algo.utils.decorator import metric_time


class BaseStrategy:
    def __init__(self):
        self.model = None

    def load_model_method(self, model_dir: str, model_names):
        _sensor_model_name = model_names["sensor_model"]
        _model_file_path = os.path.join(model_dir, f"{_sensor_model_name}.pkl")
        if not os.path.exists(_model_file_path):
            logger.error(f"\n模型文件不存在：{_model_file_path}!")
        with open(_model_file_path, 'rb') as f:
            self.model = pickle.load(f)

    @metric_time
    def strategy_method(self, device_data):
        features: pd.DataFrame = self.model.process(device_data)
        if features.empty:
            logger.error(f"预测数据为空，请检查设备状态！")
        features['prediction'] = self.model.predict(features)
        logger.debug(features["prediction"].tolist())
        return features


def anomaly_detect(x):
    if any(x[config_center.mean_abs_z_score[:6]].values > config_center.anomaly_detection_thresh_array[:6]):
        return 11
    elif any(x[config_center.mean_abs_z_score[6:]].values > config_center.anomaly_detection_thresh_array[6:]):
        return 18
    return 0


class AnomalyDetectionStrategy:
    def __init__(self):
        self.model = None

    def load_model_method(self, model_dir: str, model_names):
        pass

    @metric_time
    def strategy_method(self, device_data):
        features = feature_catalog_v5(device_data)

        features["prediction"] = features[config_center.mean_abs_z_score].apply(anomaly_detect, axis=1)
        if features.empty:
            logger.error(f"预测数据为空，请检查设备状态！")

        logger.debug(features["prediction"].tolist())
        return features


def combine_func(x):
    if x["anomaly_result"] == 0:
        return x["anomaly_result"]

    if x["_class"] != 0:
        return x["_class"]

    return 9


def combine_filter_func(x):
    if x["anomaly_result"] == 0:
        return x["anomaly_result"]

    # 是入侵类型，同时误报类别不是轻微晃动、风雨或车辆误报
    if x["_class"] != 0 and x["_filter_class"] not in {0, 9, 10, 18}:
        return x["_class"]

    return x["_filter_class"]


class CombineStrategy:
    def __init__(self):
        self.model = None

    def load_model_method(self, model_dir: str, model_names):
        _sensor_model_name = model_names["sensor_model"]
        _model_file_path = os.path.join(model_dir, f"{_sensor_model_name}.pkl")
        if not os.path.exists(_model_file_path):
            logger.error(f"\n模型文件不存在：{_model_file_path}!")
        with open(_model_file_path, 'rb') as f:
            self.model = pickle.load(f)

    @metric_time
    def strategy_method(self, device_data):
        features: pd.DataFrame = self.model.process(device_data)

        features["anomaly_result"] = features[config_center.mean_abs_z_score].apply(anomaly_detect, axis=1)
        features['_class'] = self.model.predict(features)
        features["prediction"] = features[["anomaly_result", "_class"]].apply(combine_func, axis=1)

        if features.empty:
            logger.error(f"预测数据为空，请检查设备状态！")

        logger.debug(features["prediction"].tolist())
        return features


class CombineFilterStrategy:
    def __init__(self):
        self.sensor_model = None
        self.filter_model = None

    def load_model_method(self, model_dir: str, model_names):
        _sensor_model_name = model_names["sensor_model"]
        _model_file_path = os.path.join(model_dir, f"{_sensor_model_name}.pkl")
        if not os.path.exists(_model_file_path):
            logger.error(f"\n模型文件不存在：{_model_file_path}!")
        with open(_model_file_path, 'rb') as f:
            self.sensor_model = pickle.load(f)

        if "filter_model" in model_names:
            _filter_model_name = model_names["filter_model"]
            _model_file_path = os.path.join(model_dir, f"{_filter_model_name}.pkl")
            if not os.path.exists(_model_file_path):
                logger.error(f"\n模型文件不存在：{_model_file_path}!")
            with open(_model_file_path, 'rb') as f:
                self.filter_model = pickle.load(f)

    @metric_time
    def strategy_method(self, device_data):
        features: pd.DataFrame = self.sensor_model.process(device_data)

        # sensor_model需要包含平均波动幅度特征
        features["anomaly_result"] = features[config_center.mean_abs_z_score].apply(anomaly_detect, axis=1)
        features['_class'] = self.sensor_model.predict(features)

        if self.filter_model is None:
            features["prediction"] = features[["anomaly_result", "_class"]].apply(combine_func, axis=1)
            logger.debug(features[config_center.device_ids + ["anomaly_result", "_class", "prediction"]])
        else:
            filter_model_features: pd.DataFrame = self.filter_model.process(device_data)
            # 当前的部署方式，需要在sensor_model基础上训练filter_model, 因此
            # 因此，sensor_model能够识别的类别，filter_model也可以识别，但可能会有差异：精确率、召回率不同
            filter_model_features['_filter_class'] = self.filter_model.predict(filter_model_features)
            features = pd.merge(features, filter_model_features[config_center.device_ids + ["_filter_class"]],
                                on=config_center.device_ids, how="inner")
            features["prediction"] = features[["anomaly_result", "_class",
                                               "_filter_class"]].apply(combine_filter_func, axis=1)
            logger.debug(features[config_center.device_ids + ["anomaly_result", "_class", "_filter_class", "prediction"]])

        if features.empty:
            logger.error(f"预测数据为空，请检查设备状态！")

        return features

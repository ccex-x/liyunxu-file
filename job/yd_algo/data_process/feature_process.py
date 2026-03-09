import functools
import os
from abc import abstractmethod
from pathlib import Path

from loguru import logger
import pandas as pd

from yd_algo.config.base_config_parser import ConfigParser
from yd_algo.data_process import feature_box, processor_func
from yd_algo.data_process.calculate_device_info import get_device_info
from yd_algo.deployment import config_center
from yd_algo.utils.time import timestamp_to_any_datetime, current_time


class BaseProcessor:
    def __init__(self, _data_dir, load_device_info=False, save_device_info=False, **kwargs):
        self.config = ConfigParser(_data_dir)

        self._device_info = None
        self.load_device_info = load_device_info
        self.save_device_info = save_device_info
        self._processor_func = None

        self.feature_map = {"timestamp": ["min", "max"]}
        self.feature_rename_map = {}

    @property
    def use_columns(self):
        return self.feature_rename_map.values()

    @property
    def processor_func(self):
        return self._processor_func

    @property
    def device_info(self):
        if self._device_info is not None:
            return self._device_info

        device_info_path = Path(self.data_dir) / "device_info.csv"
        if self.load_device_info:
            logger.info(f"加载本地静止标准差文件: {device_info_path}")
            self._device_info = pd.read_csv(device_info_path)
            return self._device_info

        self._device_info = get_device_info(self.mark_label_dir)
        if self.save_device_info:
            self._device_info.to_csv(device_info_path, index=False, header=True)

        return self._device_info

    @property
    def data_dir(self):
        return self.config.data_dir

    @property
    def mark_label_dir(self):
        return self.config.mark_label_dir

    @property
    def train_data_dir(self):
        return self.config.train_data_dir

    @property
    def label_name(self):
        return self.config.label_name

    @abstractmethod
    def get_train_data(self, load=False) -> pd.DataFrame:
        pass

    def save_train_data(self, _train_data):
        save_path = Path(self.config.train_data_dir) / "train.csv"
        logger.info(f"保存训练集到目录: {save_path}")
        _train_data.to_csv(save_path, index=False)

    def save_predictions(self, _predictions):
        save_path = Path(self.config.predict_dir) / f"train_{current_time()}.csv"
        logger.info(f"保存预测数据到目录: {save_path}")
        _predictions.to_csv(save_path, index=False)


class FeatureProcessor1(BaseProcessor):
    def __init__(self, _data_dir, load_device_info=False, save_device_info=False, **kwargs):
        super().__init__(_data_dir, load_device_info=load_device_info, save_device_info=save_device_info)

        self.feature_agg_func_dict = {
            "has_minus_one": feature_box.has_minus_one,
            "mean_abs_z_score": feature_box.mean_abs_dev,
            "max_abs_z_score": feature_box.max_abs_z_score,
            "abs_z_score_over_threshold": feature_box.abs_z_score_over_threshold,
            "peak_to_peak_z_score": feature_box.peak_to_peak_z_score,
            "zero_crossing_rate": feature_box.zero_crossing_rate,
            "peak_freq": feature_box.peak_freq,
            "freq_variance": feature_box.freq_variance,
            "centroid_freq": feature_box.centroid_freq,
        }

        self.set_processor_func(**kwargs)

    def set_processor_func(self, data_processor_func_name, use_features=None, **kwargs):
        _processor_func = getattr(processor_func, data_processor_func_name)
        self.set_feature_maps(use_features)
        self._processor_func = functools.partial(_processor_func, feature_map=self.feature_map,
                                                 feature_rename_map=self.feature_rename_map, **kwargs)

    def set_feature_maps(self, use_features: dict = None) -> None:
        if use_features is None:
            use_features = {axis_col: self.feature_agg_func_dict.keys() for axis_col in config_center.axis_cols}

        for axis_col, feature_names in use_features.items():
            self.feature_map[axis_col] = [self.feature_agg_func_dict[feature_name] for feature_name in feature_names]
            for feature_name in feature_names:
                self.feature_rename_map[
                    f"{axis_col}_{self.feature_agg_func_dict[feature_name].__name__}"] = f"{axis_col}_{feature_name}"

    def get_train_data(self, load=False):
        if load:
            train_fp_lst = [Path(self.train_data_dir) / fn for fn in os.listdir(self.train_data_dir)
                            if fn.endswith(".csv") and fn.startswith("train")]

            logger.info(f"加载训练数据: {train_fp_lst}")
            return pd.concat([pd.read_csv(_fp) for _fp in train_fp_lst], ignore_index=True)

        train_data_lst = []
        for _fp, _df in self.get_sensor_data():
            logger.info(f"Processing {os.path.basename(_fp)}")

            label = _df[self.label_name].values[0]
            _df["timestamp"] = pd.to_datetime(_df["time"], format='mixed').apply(lambda x: x.timestamp() * 1000)
            # 过滤掉可能是离线的异常数据
            _df = _df[(_df == -1).sum(axis=1) == 0].reset_index(drop=True)
            features = self.processor_func(df={"sensor": _df}, device_info=self.device_info, mode="train")
            features["start_time"] = features["timestamp_min"].apply(lambda x: timestamp_to_any_datetime(x))
            features["end_time"] = features["timestamp_max"].apply(lambda x: timestamp_to_any_datetime(x))

            features.insert(0, self.label_name, label)
            train_data_lst.append(features)

        logger.info("所有打标数据已处理完毕。")
        _train_data = pd.concat(train_data_lst, ignore_index=True)
        if _train_data.empty:
            raise Exception("训练数据为空，请检查上传的训练数据!")

        return _train_data

    def check_valid(self):
        if not os.path.exists(self.mark_label_dir):
            raise Exception("训练数据为空，请检查上传的训练数据!")

        fn_lst = os.listdir(self.mark_label_dir)
        if len(fn_lst) == 0:
            raise Exception("未检测到上传的打标数据，请检查上传的训练数据!")

        _label_set = set()
        for _fn in fn_lst:
            if not _fn.endswith(".csv"):
                continue
            _fp = os.path.join(self.mark_label_dir, _fn)
            _df = pd.read_csv(_fp)
            for col in config_center.axis_cols + ["time", "label"]:
                try:
                    if col == "time":
                        pd.to_datetime(_df[col], format='mixed')
                    else:
                        _df[col].astype(int)
                except Exception as e:
                    logger.error(f"{col}列类型错误：{e}")
                    raise Exception(f"输入数据{col}列类型错误，输入数据上传可能有截断!")
            _label_set.update(set(_df[self.label_name].tolist()))

        if len(set(_label_set)) == 0:
            raise Exception(f"打标数据文件为空, 请检查打标数据文件!")

        if len(_label_set) < 2 and not self.load_device_info:
            raise Exception(f"训练数据校验异常, 打标数据文件至少要包含两种类别, 仅提供了类别: {_label_set}")

    def get_sensor_data(self):
        logger.info(f"检查打标数据的有效性")
        self.check_valid()

        for _fn in os.listdir(self.mark_label_dir):
            if not _fn.endswith(".csv"):
                continue
            _fp = os.path.join(self.mark_label_dir, _fn)
            yield _fp, pd.read_csv(_fp)


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Sensor Detection Server',
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-d', dest='data_dir', help="yaml format file path: default use deploy.yml under project dir")
    parser.add_argument('--load_device_info', dest='load_device_info', action='store_true',
                        help="load device info from local file")
    parser.add_argument('--min_periods', dest='min_periods', help="load device info from local file")
    parser.add_argument('--feature_func', dest='feature_func', default="feature_catalog_v5",
                        help="load device info from local file")
    parser.add_argument('--debug', dest='debug', action='store_true', help="open debug mode")
    opts = parser.parse_args()

    config_center.init(_data_dir=opts.data_dir, mode="data", logger_prefix="data", _open_debug=opts.debug)

    feature_processor1 = FeatureProcessor1(_data_dir=config_center.data_dir, data_processor_func_name=opts.feature_func,
                                           load_device_info=opts.load_device_info, min_periods=8, window_size="3s")
    train_data = feature_processor1.get_train_data()
    feature_processor1.save_train_data(train_data)

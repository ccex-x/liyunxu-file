import pandas as pd
import importlib
from loguru import logger

from yd_algo.config.strategy_config import StrategyConfig
from yd_algo.utils.decorator import metric_time


class StrategyManager:
    def __init__(self, strategy_config: StrategyConfig):
        self.config = strategy_config
        self.strategy_module = importlib.import_module(f"yd_algo.predict.strategy")

        self.strategy_class = {}
        self.strategy_method = {}
        self.strategy_weights = {}

    @property
    def model_dir(self):
        return self.config.model_dir

    @property
    def strategy_names(self):
        return self.config.strategy_names

    @property
    def strategy_config(self):
        return self.config.internal_strategy_config

    def get_strategy_class(self, internal_strategy_name):
        return self.strategy_config.get(internal_strategy_name).get("strategy_class")

    def get_load_model_method(self, internal_strategy_name):
        return self.strategy_config.get(internal_strategy_name).get("load_model_method")

    def get_strategy_method(self, internal_strategy_name):
        return self.strategy_config.get(internal_strategy_name).get("strategy_method")

    def get_strategy(self, _strategy_name, _model_names):
        internal_strategy_name = _model_names.get("internal_strategy_name", "default_strategy")
        _strategy_class_name = self.get_strategy_class(internal_strategy_name)
        _load_model_method_name = self.get_load_model_method(internal_strategy_name)
        _strategy_method_name = self.get_strategy_method(internal_strategy_name)

        strategy_class = getattr(self.strategy_module, _strategy_class_name)()
        getattr(strategy_class, _load_model_method_name)(self.model_dir, _model_names)

        logger.info(f"策略加载成功：{_strategy_name}, {_model_names}")
        return strategy_class, _strategy_method_name

    def load_strategies(self):
        for _strategy_name in self.strategy_names:
            _strategy_model_dict = self.config.deploy_strategy_config.get(_strategy_name)
            strategy_class, strategy_method_name = self.get_strategy(_strategy_name, _strategy_model_dict)
            self.strategy_class[_strategy_name] = strategy_class
            self.strategy_method[_strategy_name] = strategy_method_name

    def strategy_name_apply(self, x):
        device_key = f"""{x["group_ip"]}_{x["CAN"]}_{x["sensorNo"]}"""
        if device_key not in self.config.device_strategy_name_map:
            return "default_strategy"

        return self.config.device_strategy_name_map[device_key]

    @metric_time
    def infer(self, device_data):
        if len(self.strategy_names) == 0:
            logger.warning("当前无启用策略，跳过本次推理！")
            return pd.DataFrame()

        if len(self.strategy_names) == 1:
            _strategy_name = self.strategy_names[0]
            return getattr(self.strategy_class[_strategy_name],
                           self.strategy_method[_strategy_name])(device_data)

        sensor_data = device_data["sensor"]
        device_info = device_data["device_info"]

        sensor_data["strategy_name"] = sensor_data.apply(self.strategy_name_apply, axis=1)
        prediction_lst = []
        for group_name, group_data in sensor_data.groupby("strategy_name"):
            _predictions = getattr(self.strategy_class[group_name],
                                   self.strategy_method[group_name])({"sensor": group_data,
                                                                      "device_info": device_info})
            prediction_lst.append(_predictions)

        return pd.concat(prediction_lst, ignore_index=True)

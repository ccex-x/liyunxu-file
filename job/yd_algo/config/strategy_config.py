from loguru import logger

from yd_algo.config.base_config_parser import ConfigParser


class StrategyConfig:
    def __init__(self, config: ConfigParser):
        self.config = config

        self.model_dir = self.config.model_dir
        self.deploy_strategy_config = self.config.deploy_config.get("strategy_names")
        self.internal_strategy_config = self.config.internal_config.get("strategy")
        self.strategy_names = self.get_strategy_names()
        self.device_strategy_name_map = self.get_device_strategy_name_map()

    @property
    def internal_strategy_names(self):
        return list(self.internal_strategy_config.keys())

    def get_strategy_names(self):
        _strategy_names = []
        for _strategy_name in self.deploy_strategy_config.keys():
            _internal_strategy_name = self.deploy_strategy_config.get(_strategy_name).get("internal_strategy_name",
                                                                                          "default_strategy")
            if _internal_strategy_name not in self.internal_strategy_config:
                _msg = f"内置策略不含{_internal_strategy_name}！请检查配置文件重新修改！"
                logger.error(_msg)
                raise Exception(_msg)
            if self.deploy_strategy_config.get(_strategy_name).get("enable", True):
                _strategy_names.append(_strategy_name)

        return _strategy_names

    def get_device_strategy_name_map(self):
        device_strategy_name_map = {}
        for _strategy_name in self.strategy_names:
            device = self.deploy_strategy_config.get(_strategy_name).get("device")
            if device is None:
                if "default_strategy" in device_strategy_name_map:
                    _msg = f"{_strategy_name}未配置device参数！已经存在默认策略，请检查配置文件！"
                    logger.error(_msg)
                    raise Exception(_msg)
                device_strategy_name_map["default_strategy"] = _strategy_name
            elif not isinstance(device, dict) or len(device) == 0:
                _msg = f"device参数类型错误，必须为字典类型，且不能为空！请检查配置文件！"
                logger.error(_msg)
                raise Exception(_msg)
            else:
                for _group_ip in device:
                    for _can_no in device[_group_ip]:
                        for _sensor_no in device[_group_ip][_can_no]:
                            device_key = f"{_group_ip}_{_can_no}_{_sensor_no}"
                            if device_key in device_strategy_name_map:
                                _msg = f"device参数有重复: {device_key}！请检查配置文件！"
                                logger.error(_msg)
                                raise Exception(_msg)
                            device_strategy_name_map[device_key] = _strategy_name

        return device_strategy_name_map




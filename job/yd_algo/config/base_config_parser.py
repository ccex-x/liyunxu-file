import os
from pathlib import Path

from dynaconf import Dynaconf
from loguru import logger

from yd_algo.utils.time import current_date


class ConfigParser:
    def __init__(self, _data_dir):
        self.data_dir = _data_dir

        self.config_dir = Path(self.data_dir) / "config"
        self._config_path = Path(self.config_dir) / "deploy.yml"
        if not os.path.exists(self._config_path):
            msg = f"未设置配置文件!"
            logger.error(msg)
            raise Exception(msg)

        logger.info(f"加载配置文件: {os.path.abspath(self._config_path)}")

        self.model_dir = Path(self.data_dir) / "model"
        logger.info(f"模型存放路径: {os.path.abspath(self.model_dir)}")

        self._mark_label_dir = Path(self.data_dir) / "mark_label"

        self._train_dir = Path(self.data_dir) / "train"
        self._predict_dir = Path(self.data_dir) / "predict"

        _deploy_config = Dynaconf(envvar_prefix="DYNACONF", settings_files=[self._config_path])
        _env_name = _deploy_config.get("env")
        self._deploy_config = _deploy_config.get(_env_name)

        _internal_config_path = os.path.abspath("./config/internal_config.yml")
        self._internal_config = Dynaconf(envvar_prefix="DYNACONF", settings_files=[_internal_config_path])

        if self.deploy_config.get("alarm") is None:
            self.alarm_query_expression = "prediction not in [0]"
        else:
            self.alarm_query_expression = self.deploy_config.get("alarm").get("query", "prediction not in [0]")

        if self.deploy_config.get("anomaly_detection_strategy") is None:
            self.anomaly_detection_thresh_array = [3] * 9
        else:
            self.anomaly_detection_thresh_array = self.deploy_config.get("anomaly_detection_strategy").get("thresh_array")

    @property
    def label_name(self):
        return "label"

    @property
    def mark_label_dir(self):
        _datadir = Path(self._mark_label_dir) / current_date()
        Path(_datadir).mkdir(parents=True, exist_ok=True)
        return _datadir

    @property
    def train_data_dir(self):
        _datadir = Path(self._train_dir) / current_date()
        Path(_datadir).mkdir(parents=True, exist_ok=True)
        return _datadir

    @property
    def predict_dir(self):
        _datadir = Path(self._predict_dir) / current_date()
        Path(_datadir).mkdir(parents=True, exist_ok=True)
        return _datadir

    @property
    def deploy_config(self):
        return self._deploy_config

    @property
    def internal_config(self):
        return self._internal_config

    @property
    def groups(self):
        return self.deploy_config.get("groups")

    @property
    def dispatch(self):
        return self.deploy_config.get("dispatch")

    @property
    def celery_config(self):
        return self.deploy_config.get("celery")

    @property
    def verify_config(self):
        return self.deploy_config.get("verify")

    @property
    def auto_init_std_config(self):
        return self.deploy_config.get("auto_init_std")

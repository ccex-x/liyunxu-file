from yd_algo.config.base_config_parser import ConfigParser


class TrainConfig(ConfigParser):
    def __init__(self, _data_dir):
        super().__init__(_data_dir)

        _processor_name = self.data_processor_config.get("processor")
        self._data_processor_module, self._data_processor_class_name =\
            self.data_processor_config.get(_processor_name).get("processor_class").split(":")
        self._data_processor_func_name = self.data_processor_config.get(_processor_name).get("processor_func")

    @property
    def data_processor_config(self):
        return self.train_config.get("data_process")

    @property
    def data_processor_func_name(self):
        return self._data_processor_func_name

    @property
    def data_processor_module(self):
        return self._data_processor_module

    @property
    def use_features(self):
        return self.train_config.get("use_features")

    @property
    def data_processor_class_name(self):
        return self._data_processor_class_name

    @property
    def algorithm_class(self):
        return self.model_config.get("algorithm")

    @property
    def train_encode(self):
        return self.internal_config.get("train").get("train_encode")

    @property
    def train_config(self):
        return self.internal_config.get("train").get(self.train_encode)

    @property
    def model_config(self):
        return self.train_config.get("model")

    @property
    def window_size(self):
        return self.data_processor_config.get("window_size")

    @property
    def min_periods(self):
        return self.data_processor_config.get("min_periods")

    @property
    def parameters(self):
        # 需要转换为dict对象，否则模型无法序列化
        return dict(self.model_config.get("parameters"))


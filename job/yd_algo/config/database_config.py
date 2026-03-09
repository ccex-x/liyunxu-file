from yd_algo.config.base_config_parser import ConfigParser


class DataBaseConfig:
    def __init__(self, config: ConfigParser):
        self.config = config

    @property
    def database_config(self):
        return self.config.deploy_config.get("database")


class RedisConfig(DataBaseConfig):
    def __init__(self, config: ConfigParser):
        super().__init__(config)

        url_format = "redis://:{password}@{host}:{port}/{dbname}"
        self.url = url_format.format(**self.database_config.get("redis"))
from pathlib import Path

from dynaconf import Dynaconf


class ConfigParser:
    def __init__(self, config_dir):
        config_path = Path(config_dir) / "config.yml"
        self.config = Dynaconf(envvar_prefix="DYNACONF", settings_files=[config_path])

    @property
    def server_ip(self):
        return self.config.get("server_ip")

    @property
    def start_date(self):
        return self.config.get("start_date")

    @property
    def start_time(self):
        return self.config.get("start_time")

    @property
    def end_date(self):
        return self.config.get("end_date")

    @property
    def end_time(self):
        return self.config.get("end_time")

    @property
    def output_dir(self):
        return self.config.get("output_dir")
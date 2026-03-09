from yd_algo.config.base_config_parser import ConfigParser


class URL:
    def __init__(self, url_format, enable, **kwargs):
        self.url = url_format.format(**kwargs)

        self.enable = enable


class RequestConfig:
    def __init__(self, config: ConfigParser):
        self._config = config.deploy_config.get("request")

        for key, value in self._config.items():
            kwargs = {k : v for k, v in value.items() if k not in {"url_format", "enable"}}
            url_format = value.get("url_format")
            enable = value.get("enable", True)
            setattr(self, f"{key}_url", URL(url_format, enable=enable, **kwargs))

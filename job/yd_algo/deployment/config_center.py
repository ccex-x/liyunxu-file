import os

from yd_algo.utils.log import init_logging
from yd_algo.config.base_config_parser import ConfigParser
from yd_algo.config.database_config import DataBaseConfig, RedisConfig
from yd_algo.config.request_config import RequestConfig
from yd_algo.config.strategy_config import StrategyConfig
from yd_algo.utils import database
from yd_algo.utils.database import Mysql, VerifyMysql, InfluxDB
from yd_algo.utils.request_api import Request
from yd_algo.strategy.strategy_manager import StrategyManager

strategy_manager: StrategyManager = None
log_dir = None
config_parser: ConfigParser = None
infer = None
request_class: Request = None
data_dir = None
project_dir = None
device_info = None
mysql: Mysql = None
verify_mysql: VerifyMysql = None
influxdb: InfluxDB = None
device_ids = None
axis_cols = None
executor1 = None
executor2 = None
enable_device = False
device_latency = None
mix_device = False
enable_mix = False
enable_fengyu = False
wind_speed = None
rain_diff = None
fengyu_interval = None
pass_alarm_types = None
redis_url = None
strategy_config: StrategyConfig = None
mean_abs_z_score = None
init_success = False
encode_key = None
redis_client = None
anomaly_detection_thresh_array: list = None

train_logger = None
alarm_logger = None


def init(_data_dir, mode="predict", logger_prefix="yd_algo", _open_debug=False):
    global data_dir, log_dir, project_dir, config_parser, infer, request_class, \
        strategy_manager, device_info, init_success, mysql, verify_mysql, influxdb, device_ids, \
        axis_cols, executor1, executor2, enable_device, device_latency, enable_mix, mix_device, enable_fengyu, \
        wind_speed, rain_diff, fengyu_interval, pass_alarm_types, redis_url, strategy_config, \
        mean_abs_z_score, anomaly_detection_thresh_array, train_logger, alarm_logger, encode_key, redis_client

    encode_key = "algo@ediantec"
    _deploy_dir = os.path.dirname(__file__)
    _yd_algo_dir = os.path.dirname(_deploy_dir)
    project_dir = os.path.dirname(_yd_algo_dir)

    device_ids = ["group_ip", "CAN", "sensorNo"]
    axis_cols = ["X1", "Y1", "Z1", "X2", "Y2", "Z2", "X3", "Y3", "Z3"]
    mean_abs_z_score = [f"{col}_mean_abs_z_score" for col in axis_cols]

    data_dir = _data_dir
    train_logger, alarm_logger = init_logging(_data_dir, logger_prefix, _open_debug, extra=True)

    if mode in {"deploy", "predict", "data"}:
        config_parser = ConfigParser(_data_dir)

    if mode in {"deploy", "predict"}:
        request_config = RequestConfig(config_parser)
        request_class = Request(request_config)

        verify_config = config_parser.verify_config
        enable_mix = verify_config.get("enable")
        mix_device = verify_config.get("select")
        enable_device = verify_config.get(mix_device).get("enable")
        device_latency = verify_config.get(mix_device).get("latency")
        enable_fengyu = verify_config.get("fengyu").get("enable")
        wind_speed = verify_config.get("fengyu").get("speed")
        rain_diff = verify_config.get("fengyu").get("rain")
        fengyu_interval = verify_config.get("fengyu").get("interval")
        pass_alarm_types = {9, 18} if verify_config.get("pass_alarm_types") is None else verify_config.get(
            "pass_alarm_types")

        database_config = DataBaseConfig(config_parser)
        redis_url = RedisConfig(config_parser).url
        strategy_config = StrategyConfig(config_parser)
        influxdb = database.InfluxDB(database_config)
        mysql = database.Mysql(database_config)
        verify_mysql = database.VerifyMysql(database_config)

    if mode == "predict":
        strategy_manager = StrategyManager(strategy_config)
        strategy_manager.load_strategies()
        anomaly_detection_thresh_array = config_parser.anomaly_detection_thresh_array

    init_success = True

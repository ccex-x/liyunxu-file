import os
import pathlib

from loguru import logger

from yd_algo.deployment import config_center
from yd_algo.config.base_config_parser import ConfigParser
from yd_algo.utils.decorator import metric_time
from yd_algo.utils.time import any_datetime_to_utc, time_diff, split_time


class ExportData:
    def __init__(self):
        self._config = ConfigParser(config_center.data_dir)
        self._version = 2

    @property
    def export_data_config(self):
        return self._config.deploy_config.get("export_data")

    @property
    def save_dir(self):
        return self._config.mark_label_dir

    def _get_group_ip_table(self, group_ip):
        return "Group_" + group_ip.replace(".", "_").replace(".", "_")

    def export_query_lst(self):
        query_list = []
        for _query_line in self.export_data_config:
            start, end, group_ip, can_no, sensor_no, label = [_val.strip() for _val in _query_line.split(",")]
            if group_ip == "10":
                query_list.append([start, end, group_ip, can_no, sensor_no, label])
                continue
            group_ip_list = []
            if len(group_ip) == 0:
                group_ip_list = config_center.mysql.query('select ip from group_controller where status = 0')['ip'].tolist()
            if len(group_ip) != 0 and len(can_no) != 0 and len(sensor_no) != 0 or \
                    time_diff(start, end) <= 3 * 60 * 60 and len(group_ip) != 0:
                query_list.append([start, end, group_ip, can_no, sensor_no, label])
                continue

            if time_diff(start, end) <= 3 * 60 * 60 and len(group_ip) == 0:
                for ip in group_ip_list:
                    query_list.append([start, end, ip, can_no, sensor_no, label])
                continue
            logger.info(f"待导出数据的时间范围超过了3小时，将会按整点拆分导出！")
            time_intervals = split_time(start, end)
            for time_interval in time_intervals:
                _start, _end = time_interval
                if len(group_ip) == 0:
                    for ip in group_ip_list:
                        query_list.append([_start, _end, ip, can_no, sensor_no, label])
                else:
                    query_list.append([_start, _end, group_ip, can_no, sensor_no, label])

        return query_list

    def make_save_path(self, _query_arg):
        start, end, group_ip, can_no, sensor_no, label = _query_arg
        group_ip_table = self._get_group_ip_table(group_ip)
        if group_ip != "10":
            name = f'{group_ip_table}_{can_no if can_no else None}_{sensor_no if sensor_no else None}_{start}_{end}.csv'
        else:
            name = f'{group_ip}_{start}_{end}.csv'
        # 替换时间中的冒号和空格，避免文件名错误
        name = name.replace(':', '_').replace(' ', '_')

        # 创建完整的文件路径
        pathlib.Path(self.save_dir).mkdir(parents=True, exist_ok=True)
        _save_path = os.path.join(self.save_dir, name)

        return _save_path

    def make_query_cmd(self, _query_arg):
        start, end, group_ip, can_no, sensor_no, label = _query_arg
        start, end = any_datetime_to_utc(start), any_datetime_to_utc(end)
        query_conditions = ["time >= '{}'".format(start), "time <= '{}'".format(end)]

        if group_ip == "10": # 风雨数据
            return f"""SELECT * FROM "wind" WHERE {' AND '.join(query_conditions)}"""
        if can_no:
            query_conditions.append("CAN = '{}'".format(can_no))
        if sensor_no:
            query_conditions.append("sensorNo = '{}'".format(sensor_no))

        # 构建完整的查询语句
        # SELECT * FROM "Group_192_168_1_110" WHERE time >= '2024-05-18T14:00:00Z' AND
        # time <= '2024-05-18T14:02:00Z' # infludb查询
        return f"""SELECT * FROM "{self._get_group_ip_table(group_ip)}" WHERE {' AND '.join(query_conditions)}"""

    @metric_time
    def process_query_data(self, _query_data, _query_arg):
        _, _, group_ip, _, _, label = _query_arg
        logger.info('开始处理数据')

        if group_ip == "10":
            _query_data["direction"] = _query_data["direction"].astype(float)
            _query_data["speed"] = _query_data["speed"].astype(float)
            _query_data["totalRain"] = _query_data["totalRain"].str.replace(r'[^0-9.]', '',
                                                                            regex=True).astype(float)
            return _query_data

        _query_data["label"] = int(label)
        _query_data["group_ip"] = group_ip
        # 去除空值所在的行
        df = _query_data.dropna(subset=config_center.axis_cols, how='all')
        # 去除无效的空行&0
        df.fillna(0, inplace=True)
        result_list = df[['CAN', 'sensorNo']].drop_duplicates().values.tolist()
        logger.info(f'打标的设备号: {result_list}')

        cols = ['X1', 'Y1', 'Z1', 'X2', 'Y2', 'Z2']
        zero_df = df[(df[cols] == 0).all(axis=1)]
        if len(zero_df) != 0:
            result_list = zero_df[["CAN", "sensorNo"]].drop_duplicates().values.tolist()
            logger.warning(f"""检测到{group_ip}前6轴全为0数据有{len(zero_df)}行，对应的设备如下：\n"""
                                         f"""{"; ".join(f"can: {can}, sensor: {sensor}" for can, sensor in result_list)}""")

        df["version"] = self._version
        return df

    def query_data(self, _query_arg):
        _query_cmd = self.make_query_cmd(_query_arg)

        logger.info(f'查询语句_query_cmd: {_query_cmd}')
        _query_data = config_center.influxdb.query(_query_cmd)

        return _query_data

    def save_query_data(self, _query_list):
        _no_data = True
        for _query_arg in _query_list:
            _save_path = self.make_save_path(_query_arg)
            _query_data = self.query_data(_query_arg)

            if _query_data is None or _query_data.empty:
                logger.warning(f"跳过_query_arg: {_query_arg}")
                continue
            _no_data = False
            processed_data = self.process_query_data(_query_data, _query_arg)

            processed_data.to_csv(_save_path, index=False)
            logger.info(f"{_save_path} 写入成功, 数据量: {processed_data.shape}")
        return _no_data


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Sensor Algorithm',
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-d', dest='data_dir')
    opts = parser.parse_args()
    config_center.init(mode="deploy", _data_dir=opts.data_dir, logger_prefix="deploy")

    export_data = ExportData()
    query_lst = export_data.export_query_lst()
    export_data.save_query_data(_query_list=query_lst)

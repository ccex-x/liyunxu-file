import json
import pandas as pd
import requests

from loguru import logger

from yd_algo.config.request_config import RequestConfig, URL
from yd_algo.utils.decorator import metric_time


class Request:
    def __init__(self, _request_config: RequestConfig):
        self._request_config = _request_config

    @property
    def sound_url(self) -> URL:
        return self._request_config.sound_url

    def sound_report(self, group_ip, can):
        if not self.sound_url.enable:
            logger.info('声光报警接口未启用, 跳过请求')
            return
        headers = {'Content-Type': 'application/json'}
        try:
            response = requests.post(self.sound_url.url.format(host=group_ip, CAN=can), headers=headers)

            # 检查请求是否成功
            if response.status_code == 200:
                logger.info(f'声光报警接口调用成功，IP：{group_ip}, CAN: {can}, 返回结果：{response.text}')
            else:
                logger.error(f'声光报警接口调用失败: {response.status_code}')
        except BaseException as e:
            logger.error(f'声光报警接口调用失败： {e}, '
                         f'_url: {self.sound_url.url.format(host=group_ip, CAN=can)}')

        return None

    @property
    def led_url(self) -> URL:
        return self._request_config.led_url

    def led_report(self, data, group_ip="127.0.0.1"):
        if not self.led_url.enable:
            logger.info('led报警接口未启用, 跳过请求')
            return
        # 将数据转换为 JSON 格式
        url = self.led_url.url.format(host=group_ip)
        try:
            json_data = json.dumps(data)

            headers = {'Content-Type': 'application/json'}
            response = requests.post(url, data=json_data, headers=headers)

            # 检查请求是否成功
            if response.status_code == 200:
                logger.info(f'led接口调用成功: {group_ip}, {data}, 返回结果：{response.text}')
            else:
                logger.error(f'led接口调用失败: {url}, 错误代码：{response.status_code}')
        except BaseException as e:
            logger.error(f'led报警接口调用失败： {e}, _url: {url}')

    @property
    def alarm_url(self) -> URL:
        return self._request_config.alarm_url

    def alarm_report(self, data):
        if not self.alarm_url.enable:
            logger.info('alarm报警接口未启用, 跳过请求')
            return
        try:
            # 将数据转换为 JSON 格式
            json_data = json.dumps(data)

            # 发送 POST 请求
            headers = {'Content-Type': 'application/json'}
            response = requests.post(self.alarm_url.url, data=json_data, headers=headers, timeout=0.8)

            # 检查请求是否成功
            if response.status_code == 200:
                logger.info(f'alarm报警接口返回结果： {response.text}, _url: {self.alarm_url.url}')

            else:
                logger.info(f'alarm报警接口调用失败，错误代码：{response.status_code}, _url: {self.alarm_url.url}')
        except BaseException as e:
            logger.error(f'alarm报警接口调用失败： {e}, _url: {self.alarm_url.url}')

    @property
    def revise_alarm_url(self) -> URL:
        return self._request_config.revise_alarm_url

    def revise_alarm(self, data):
        try:
            # 将数据转换为 JSON 格式
            json_data = json.dumps(data)

            # 发送 POST 请求
            headers = {'Content-Type': 'application/json', "Connection": "close"}
            response = requests.post(self.revise_alarm_url.url, data=json_data, headers=headers)

            # 检查请求是否成功
            if response.status_code == 200:
                logger.info(f'revise-alarm接口返回结果： {response.text}')
            else:
                logger.info(f'revise-alarm接口调用失败，错误代码：{response.status_code}, _url: {self.revise_alarm_url.url}')
        except BaseException as e:
            logger.error(f'revise-alarm接口调用失败： {e}, _url: {self.revise_alarm_url.url}')

    @property
    def sensor_url(self) -> URL:
        return self._request_config.sensor_url

    @metric_time
    def request_sensor(self, group_ip="127.0.0.1"):
        """
        调用接口获取实时传感器数据，并转换为DataFrame。
        :param group_ip
        :return: pandas.DataFrame 或 None（如果发生错误）
        """
        url = self.sensor_url.url.format(host=group_ip)
        headers = {'Content-Type': 'application/json'}

        try:
            # 发送POST请求
            # logger.debug(f'request {url}')
            response = requests.post(url, headers=headers, timeout=0.5)
            response.raise_for_status()  # 如果请求返回了失败的HTTP状态码，将抛出异常

            # 获取result字段并转换为DataFrame
            result_group = response.json().get('result', [])
            df = pd.DataFrame(result_group)

            if df.empty:
                logger.error(f"{group_ip}未获取到传感器数据, 请检查设备状态！url: {url}")

            return df
        except requests.RequestException as e:
            # 捕获请求相关的异常
            logger.error(f"请求失败: {e}")
        except ValueError as e:
            # 捕获JSON解码或DataFrame创建过程中的异常
            logger.error(f"数据处理失败: {e}")
        except Exception as e:
            # 捕获其他所有类型的异常
            logger.error(f"未预料的异常: {e}")

        logger.error(f"{group_ip}未获取到传感器数据, 请检查设备状态！url: {url}")

        return pd.DataFrame()

    @property
    def export_callback_url(self) -> URL:
        return self._request_config.export_callback_url

    def export_callback(self, data):
        # 将数据转换为 JSON 格式
        json_data = json.dumps(data)

        # 发送 POST 请求
        headers = {'Content-Type': 'application/json'}
        response = requests.post(self.export_callback_url.url, data=json_data, headers=headers)

        # 检查请求是否成功
        if response.status_code == 200:
            logger.info(f'导出数据回调接口返回结果： {response.text}')
        else:
            logger.error('接口调用失败')
            logger.error(f'错误代码： {response.status_code}')

    @property
    def train_callback_url(self) -> URL:
        return self._request_config.train_callback_url

    def train_callback(self, data):
        # 将数据转换为 JSON 格式
        json_data = json.dumps(data)

        # 发送 POST 请求
        headers = {'Content-Type': 'application/json'}
        response = requests.post(self.train_callback_url.url, data=json_data, headers=headers)

        # 检查请求是否成功
        if response.status_code == 200:
            logger.info(f'训练回调接口返回结果： {response.text}, url: {self.train_callback_url.url}')
        else:
            logger.error('接口调用失败')
            logger.error(f'错误代码： {response.status_code}, url: {self.train_callback_url.url}')

    @property
    def deploy_callback_url(self) -> URL:
        return self._request_config.deploy_callback_url

    def deploy_callback(self, data):
        try:
            # 将数据转换为 JSON 格式
            json_data = json.dumps(data)

            # 发送 POST 请求
            headers = {'Content-Type': 'application/json'}
            response = requests.post(self.deploy_callback_url.url, data=json_data, headers=headers)

            # 检查请求是否成功
            if response.status_code == 200:
                logger.info(f'训练回调接口返回结果： {response.text}, url: {self.deploy_callback_url.url}')
            else:
                logger.error('接口调用失败')
                logger.error(f'错误代码： {response.status_code}, url: {self.deploy_callback_url.url}')
        except Exception as e:
            logger.error(f"回调接口请求失败：{e}, url: {self.deploy_callback_url.url}")

    @property
    def video_url(self) -> URL:
        return self._request_config.video_url

    @metric_time
    def video_detect(self, data):
        # 发送 POST 请求
        headers = {'Content-Type': 'application/json', "Connection": "close"}
        _url = f"{self.video_url.url}?{'&'.join(f'{k}={v}' for k, v in data.items())}"
        try:
            logger.info(f"视频检测接口开启状态: {self.video_url.enable}")
            if self.video_url.enable:
                logger.info(f"调用视频检测接口参数_url: {_url}")
                json_res = requests.get(_url, headers=headers).json()
                logger.info(f"视频检测接口返回结果：{json_res}")
                return {"person_type": int(json_res['result']["isPerson"]),
                        "car_type": int(json_res['result']["isCar"])}
        except BaseException as e:
            logger.error(f'视频检测接口调用失败： {e}, _url: {_url}')

        return None

    @property
    def mix_url(self) -> URL:
        return self._request_config.mix_url

    @metric_time
    def request_mix(self, data):
        # 发送 POST 请求
        headers = {'Content-Type': 'application/json'}
        try:
            rsp = requests.post(self.mix_url.url, json=data, headers=headers)
            logger.info(rsp.json())
        except BaseException as e:
            logger.error(f'请求服务器融合处理失败： {e}, url: {self.mix_url.url}')
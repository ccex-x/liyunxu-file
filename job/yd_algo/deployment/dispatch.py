import traceback

import aiohttp
import asyncio
from loguru import logger
import threading

from yd_algo.deployment import config_center, library, init_std


class DeviceDispatcher:
    def __init__(self):
        self.url = "http://localhost:5001/yd_algo/detect"
        self.update_lock = asyncio.Lock()
        self.online_devices = set()
        self.session = None
        self.device_updater_loop = None
        self.device_updater_thread = None

    async def initialize(self, opts):
        """初始化配置和数据库连接"""
        config_center.init(_data_dir=opts.data_dir, mode="deploy", logger_prefix="dispatch", _open_debug=opts.debug)

    async def send_request(self, session, url, group_ip):
        data = {"group_ip": group_ip}
        _timeout = config_center.config_parser.dispatch.get("timeout", 10)

        try:
            async with session.post(url, json=data, headers={"Content-Type": "application/json"},
                                    timeout=_timeout) as response:
                status_code = response.status
                response_data = await response.json()
                if status_code != 200:
                    logger.error(f"Request for {group_ip}: Status Code: {status_code}")
                if response_data.get("code") != 200:
                    logger.error(f"Request for {group_ip}: Response Data: {response_data}")
                return response_data
        except asyncio.TimeoutError:
            logger.error(f"Request for {group_ip} timed out after {_timeout} seconds")
        except aiohttp.ClientConnectorError as e:
            logger.error(f"Request for {group_ip} failed to connect: {e}")
        except Exception as e:
            logger.error(f"Request for {group_ip} failed with an unexpected error: {e}")
        return None

    def _run_device_updater_in_thread(self):
        """在专用线程中运行设备更新器"""
        # 创建新的事件循环
        self.device_updater_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.device_updater_loop)

        try:
            # 在新循环中运行协程
            self.device_updater_loop.run_until_complete(self._device_updater_impl())
        except Exception as e:
            logger.error(f"设备更新线程异常: {e}")
        finally:
            self.device_updater_loop.close()

    async def _device_updater_impl(self):
        """设备更新器的实际实现"""
        while True:
            try:
                # 使用线程池执行同步的数据库操作
                new_devices = await asyncio.get_event_loop().run_in_executor(
                    None,
                    library.get_online_groups,
                    config_center.config_parser.groups
                )

                # 注意：这里需要线程安全的锁或者通过队列与主线程通信
                if new_devices is None:
                    logger.warning("在线设备列表查询为空!")
                    continue

                # 直接执行阻塞操作，因为我们在专用线程中
                init_std.run(new_devices)

                # 通过线程安全的方式更新主线程的数据
                await self._update_online_devices(new_devices)
                logger.info(f"更新在线设备列表: {new_devices}")

            except Exception as e:
                logger.error(f"更新设备列表失败: {e}")

            await asyncio.sleep(30)

    async def _update_online_devices(self, new_devices):
        """线程安全地更新在线设备列表"""
        # 在主事件循环中执行更新操作
        if asyncio.get_event_loop() != self.device_updater_loop:
            # 如果不在主循环，通过call_soon_threadsafe通知主循环
            asyncio.get_event_loop().call_soon_threadsafe(
                lambda: asyncio.create_task(self._safe_update_devices(new_devices))
            )
        else:
            await self._safe_update_devices(new_devices)

    async def _safe_update_devices(self, new_devices):
        """在主事件循环中安全更新设备列表"""
        async with self.update_lock:
            self.online_devices.clear()
            self.online_devices.update(new_devices)

    async def run(self):
        async with aiohttp.ClientSession() as session:
            # 启动专用线程运行设备更新器
            self.device_updater_thread = threading.Thread(
                target=self._run_device_updater_in_thread,
                daemon=True
            )
            self.device_updater_thread.start()

            while True:
                start_time = asyncio.get_event_loop().time()

                # 获取当前设备列表快照
                async with self.update_lock:
                    current_devices = list(self.online_devices)

                if not current_devices:
                    logger.warning("当前无在线设备，等待更新...")
                    await asyncio.sleep(5)
                    continue

                tasks = [self.send_request(session, self.url, group_ip) for group_ip in current_devices]
                await asyncio.gather(*tasks)

                elapsed = asyncio.get_event_loop().time() - start_time
                thresh = 0.33
                if elapsed <= thresh:
                    wait_time = max(0.1, 0.4 - elapsed)
                    logger.debug(f"所有在线一体机请求处理时间小于等于{thresh}, 等待{wait_time}秒后再执行")
                    await asyncio.sleep(wait_time)


async def main():
    import argparse

    parser = argparse.ArgumentParser(description='Sensor Dispatch Server',
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-d', dest='data_dir', default="data",
                        help="yaml format file path: default use deploy.yml under project dir")
    parser.add_argument('--debug', dest='debug', action='store_true', help="open debug mode")
    opts = parser.parse_args()

    device_dispatcher = DeviceDispatcher()
    while True:
        try:
            await device_dispatcher.initialize(opts)
            await device_dispatcher.run()
        except Exception as e:
            logger.error(f"dispatcher启动异常: {e}, 5秒后重试")
            traceback.print_exc()
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())

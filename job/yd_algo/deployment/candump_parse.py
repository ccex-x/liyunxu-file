import can
import struct
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional
import logging
import csv  # 新增CSV模块
import os

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('can_processor.log')
    ]
)

@dataclass
class SensorData:
    """传感器数据结构"""
    sensor_id: int
    gyro: List[int] = field(default_factory=lambda: [0, 0, 0])
    acc: List[int] = field(default_factory=lambda: [0, 0, 0])
    mag: List[int] = field(default_factory=lambda: [0, 0, 0])
    open_lid: int = 0  # 0:未知, 1:闭盖, 2:开盖
    last_update: float = 0

class CANDataProcessor:
    def __init__(self, interface: str = 'socketcan', channel: str = 'can0', bitrate: int = 250000):
        self.sensors: Dict[int, SensorData] = {}
        self.pending_responses: Dict[int, List[bytes]] = {}
        self.interface = interface
        self.channel = channel
        self.bitrate = bitrate
        self.bus = self._init_bus()

        # 创建CSV文件和写入器
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        self.csv_filename = "/tmp/sensor_data.csv"
        self.csv_file = open(self.csv_filename, 'w', newline='')
        self.csv_writer = csv.writer(self.csv_file)

        # 写入CSV标题行
        headers = [
            'sensor_id', 'timestamp',
            'X1', 'Y1', 'Z1',
            'X2', 'Y2', 'Z2',
            'X3', 'Y3', 'Z3',
        ]
        self.csv_writer.writerow(headers)
        logging.info(f"创建CSV文件: {self.csv_filename}")

    def _init_bus(self) -> can.Bus:
        """初始化CAN总线连接，使用新版本的接口参数"""
        try:
            # 使用新版本的接口参数
            return can.interface.Bus(
                interface=self.interface,
                channel=self.channel,
                bitrate=self.bitrate,
                receive_own_messages=False
            )
        except can.CanError as e:
            logging.error(f"初始化CAN总线失败: {e}")
            # 尝试回退到旧版参数
            try:
                return can.interface.Bus(
                    bustype=self.interface,  # 旧版参数名
                    channel=self.channel,
                    bitrate=self.bitrate,
                    receive_own_messages=False
                )
            except can.CanError as e2:
                logging.error(f"回退初始化也失败: {e2}")
                raise RuntimeError("无法初始化CAN总线连接")

    def parse_frame(self, frame: can.Message) -> Optional[dict]:
        """解析单个CAN帧"""
        if len(frame.data) != 8:
            logging.warning(f"无效帧长度: {len(frame.data)}字节")
            return None

        # 提取传感器ID (从仲裁ID)
        # 响应帧ID格式: 0x00D10001 (D1为传感器ID)
        sensor_id = (frame.arbitration_id >> 16) & 0xFF

        # 解析三轴数据
        axes = []
        for i in range(0, 6, 2):
            # 使用struct高效解析大端16位有符号整数
            try:
                value = struct.unpack('>h', frame.data[i:i+2])[0]
            except struct.error as e:
                logging.error(f"数据解析错误: {e}")
                value = 0
            axes.append(value)

        # 解析开盖状态
        lid_state = frame.data[6]
        open_lid = 0
        if lid_state == 0x00:
            open_lid = 1  # 闭盖
        elif lid_state == 0x01:
            open_lid = 2  # 开盖

        return {
            'sensor_id': sensor_id,
            'type': frame.data[7],  # 数据类型: 01=陀螺仪, 02=加速度, 03=磁力计
            'axes': axes,
            'open_lid': open_lid
        }

    def process_frame(self, frame: can.Message):
        """处理接收到的CAN帧"""
        try:
            parsed = self.parse_frame(frame)
            if not parsed:
                return

            sensor_id = parsed['sensor_id']

            # 初始化传感器数据结构
            if sensor_id not in self.sensors:
                self.sensors[sensor_id] = SensorData(sensor_id=sensor_id)
                self.pending_responses[sensor_id] = []

            # 存储接收到的帧
            self.pending_responses[sensor_id].append(frame.data)

            # 当收到3帧时处理完整数据
            if len(self.pending_responses[sensor_id]) >= 3:
                self.process_sensor_data(sensor_id)
        except Exception as e:
            logging.exception(f"处理帧时发生错误: {e}")

    def process_sensor_data(self, sensor_id: int):
        """处理完整传感器数据"""
        try:
            frames = self.pending_responses.get(sensor_id, [])
            if len(frames) < 3:
                logging.warning(f"传感器 {sensor_id:02X} 数据不完整")
                return

            sensor = self.sensors[sensor_id]

            # 处理前三帧数据
            for frame_data in frames[:3]:
                # 直接处理字节数据
                data_type = frame_data[7]
                axes = []
                for i in range(0, 6, 2):
                    try:
                        axes.append(struct.unpack('>h', frame_data[i:i+2])[0])
                    except struct.error:
                        axes.append(0)  # 解析失败时使用默认值

                lid_state = frame_data[6]
                open_lid = 0
                if lid_state == 0x00:
                    open_lid = 1
                elif lid_state == 0x01:
                    open_lid = 2

                if data_type == 0x01:  # 陀螺仪
                    sensor.gyro = axes
                elif data_type == 0x02:  # 加速度
                    sensor.acc = axes
                elif data_type == 0x03:  # 磁力计
                    sensor.mag = axes

                sensor.open_lid = open_lid
                sensor.last_update = int(time.time()*1000)

            # 保留剩余帧用于下一次处理
            self.pending_responses[sensor_id] = frames[3:]

            # 打印处理结果
            logging.info(f"\n传感器 0x{sensor_id:02X} 数据更新:")
            logging.info(f"  陀螺仪: {sensor.gyro}")
            logging.info(f"  加速度: {sensor.acc}")
            logging.info(f"  磁力计: {sensor.mag}")
            logging.info(f"  开盖状态: {'闭盖' if sensor.open_lid == 1 else '开盖' if sensor.open_lid == 2 else '未知'}")

            # 将数据写入CSV
            self.write_to_csv(sensor)

        except Exception as e:
            logging.exception(f"处理传感器数据时发生错误: {e}")

    def write_to_csv(self, sensor: SensorData):
        """将传感器数据写入CSV文件"""
        try:
            row = [
                sensor.sensor_id,
                sensor.last_update,
                *sensor.gyro,  # 陀螺仪XYZ
                *sensor.acc,   # 加速度XYZ
                *sensor.mag,   # 磁力计XYZ
            ]
            self.csv_writer.writerow(row)
            self.csv_file.flush()  # 确保数据立即写入磁盘
        except Exception as e:
            logging.error(f"写入CSV失败: {e}")

    def start(self):
        """启动CAN数据处理循环"""
        logging.info("启动CAN数据处理...")
        try:
            while True:
                try:
                    frame = self.bus.recv(timeout=1.0)
                    if frame:
                        self.process_frame(frame)
                except can.CanError as e:
                    logging.error(f"CAN通信错误: {e}")
                    # 尝试重新初始化总线
                    time.sleep(1)
                    try:
                        self.bus.shutdown()
                        self.bus = self._init_bus()
                        logging.info("CAN总线重新初始化成功")
                    except Exception as e2:
                        logging.error(f"重新初始化失败: {e2}")
        except KeyboardInterrupt:
            logging.info("\n程序已停止")
        finally:
            self.bus.shutdown()
            self.csv_file.close()  # 确保关闭CSV文件
            logging.info(f"CSV文件已保存: {os.path.abspath(self.csv_filename)}")


# 使用示例
if __name__ == "__main__":
    # 创建处理器实例
    processor = CANDataProcessor(
        interface='socketcan',  # 使用新版本参数
        channel='can0',        # CAN接口名称
        bitrate=250000          # 波特率
    )

    try:
        processor.start()
    except Exception as e:
        logging.exception("程序异常终止")
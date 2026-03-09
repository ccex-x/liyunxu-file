import pandas as pd
from datetime import timedelta, datetime
import chardet
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import threading
import hashlib
import base64
import os
import shutil
from pathlib import Path
import requests
import zipfile
import subprocess
import platform
import logging


# ====== 路径常量（兼容 Linux/Windows/麒麟）======
BASE_DIR = os.path.join(os.getcwd(), "total_data")
ALARM_DIR = os.path.join(BASE_DIR, "alarm_data")
VIDEO_DIR = os.path.join(BASE_DIR, "video_data")

logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

# ================== 工具函数 ==================

def detect_encoding(file_path, sample_bytes=100000):
    try:
        with open(file_path, 'rb') as f:
            raw = f.read(sample_bytes)
        res = chardet.detect(raw)
        return res.get('encoding') or 'utf-8'
    except Exception as e:
        logger.error("检测编码失败: %s", e)
        return 'utf-8'

def read_data_file(file_path):
    if file_path.endswith(('.xlsx', '.xls')):
        return pd.read_excel(file_path)
    else:
        encoding = detect_encoding(file_path)
        try:
            return pd.read_csv(file_path, encoding=encoding)
        except UnicodeDecodeError:
            for enc in ['utf-8', 'gbk', 'gb2312', 'gb18030', 'latin1']:
                if enc == encoding:
                    continue
                try:
                    return pd.read_csv(file_path, encoding=enc)
                except:
                    continue
            raise Exception("无法读取CSV文件")

def extract_video_ids(camera_info_str):
    if not isinstance(camera_info_str, str):
        return []
    ids = []
    try:
        parts = camera_info_str.split(';')
        for part in parts:
            fields = part.split(',')
            if len(fields) >= 2:
                video_id = fields[1].strip()
                if video_id.isdigit():
                    ids.append(video_id)
    except Exception as e:
        logger.error(f"解析camera_info出错: {e}")
    return ids

def should_skip_download(video_id, alarm_time, output_dir, threshold_seconds=3):
    if not os.path.exists(output_dir):
        return False

    for file in os.listdir(output_dir):
        if not file.endswith('.mp4'):
            continue
        try:
            parts = file.split('_')
            if len(parts) < 3:
                continue
            file_video_id = parts[1]
            file_time_str = parts[2].split('.')[0]
            file_time = datetime.strptime(file_time_str, "%Y%m%d_%H%M%S")

            if file_video_id == str(video_id) and abs(file_time - alarm_time) < timedelta(seconds=threshold_seconds):
                return True
        except Exception:
            continue
    return False

# ================== FFmpeg 检测与安装 ==================

def find_or_install_ffmpeg(custom_dir=r"D:\ffmpeg\bin"):
    """
    检查系统是否已安装FFmpeg，如果未安装：
    - Windows: 自动下载静态编译版
    - Linux/macOS: 尝试使用包管理器安装
    """
    system = platform.system()

    # 1. 检查系统PATH
    if (ffmpeg_path := shutil.which("ffmpeg")) and shutil.which("ffprobe"):
        logger.info(f"已找到FFmpeg: {ffmpeg_path}")
        return ffmpeg_path

    # 2. Windows自定义目录
    if system == "Windows":
        ffmpeg_path = Path(custom_dir) / "ffmpeg.exe"
        ffprobe_path = Path(custom_dir) / "ffprobe.exe"
        if ffmpeg_path.exists() and ffprobe_path.exists():
            return str(ffmpeg_path)

        # 自动下载 Windows 版本 FFmpeg
        logger.info("未找到FFmpeg，开始下载 Windows 版本...")
        os.makedirs(custom_dir, exist_ok=True)
        url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
        zip_path = Path(custom_dir) / "ffmpeg.zip"

        with requests.get(url, stream=True) as r:
            r.raise_for_status()
            with open(zip_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)

        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(custom_dir)

        for root, dirs, files in os.walk(custom_dir):
            if "ffmpeg.exe" in files and "ffprobe.exe" in files:
                logger.info(f"FFmpeg下载成功: {Path(root) / 'ffmpeg.exe'}")
                return str(Path(root) / "ffmpeg.exe")

        raise FileNotFoundError("FFmpeg下载或解压失败，请手动安装")

    # 3. Linux/macOS
    elif system in ("Linux", "Darwin"):
        try:
            if system == "Linux":
                subprocess.run(["sudo", "apt-get", "update"], check=True)
                subprocess.run(["sudo", "apt-get", "install", "-y", "ffmpeg"], check=True)
            elif system == "Darwin":
                subprocess.run(["brew", "install", "ffmpeg"], check=True)

            if (ffmpeg_path := shutil.which("ffmpeg")) and shutil.which("ffprobe"):
                logger.info(f"FFmpeg安装成功: {ffmpeg_path}")
                return ffmpeg_path
            else:
                raise Exception("安装完成但未找到FFmpeg可执行文件")
        except Exception as e:
            raise FileNotFoundError(f"自动安装FFmpeg失败: {e}")

    else:
        raise NotImplementedError(f"当前操作系统不支持自动安装FFmpeg: {system}")

# ================== 宇视接口封装 ==================

class UniviewClient:
    def __init__(self, base_url, username, password):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.access_token = None
        self.access_code = None
        self.encryption = "MD5"
        self.session = requests.Session()
        self.session.headers.update({
            'Content-Type': 'application/json',
            'User-Agent': 'Mozilla/5.0'
        })
        self._keepalive_thread = None
        self._stop_keepalive = False
        self._login_type = "v2"

    def _calculate_login_signature(self):
        base64_username = base64.b64encode(self.username.encode('utf-8')).decode('utf-8')
        md5_password = hashlib.md5(self.password.encode('utf-8')).hexdigest().lower()
        signature_str = base64_username + self.access_code + md5_password
        return hashlib.md5(signature_str.encode('utf-8')).hexdigest().lower()

    def login(self):
        url = f"{self.base_url}/VIID/login/{self._login_type}"
        resp = self.session.post(url, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if "AccessCode" not in data:
            raise Exception(f"第一步登录失败: {data}")
        self.access_code = data["AccessCode"]
        if "Encryption" in data:
            self.encryption = data["Encryption"]

        payload = {
            "UserName": self.username,
            "AccessCode": self.access_code,
            "LoginSignature": self._calculate_login_signature(),
            "LoginExtInfo": {}
        }

        resp = self.session.post(url, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if "AccessToken" not in data:
            raise Exception(f"第二步登录失败: {data}")
        self.access_token = data["AccessToken"]
        self._start_keepalive()
        return True

    def _start_keepalive(self):
        def keepalive_worker():
            while not self._stop_keepalive:
                try:
                    self.keepalive()
                    time.sleep(25)
                except Exception:
                    time.sleep(5)
        self._stop_keepalive = False
        self._keepalive_thread = threading.Thread(target=keepalive_worker, daemon=True)
        self._keepalive_thread.start()

    def keepalive(self):
        url = f"{self.base_url}/VIID/hadesadapter/user/keepalive"
        headers = self._get_auth_headers()
        resp = self.session.post(url, headers=headers, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("ErrCode") != 0:
            raise Exception(f"保活失败: {data}")

    def logout(self):
        self._stop_keepalive = True
        if self._keepalive_thread:
            self._keepalive_thread.join(timeout=5)
        url = f"{self.base_url}/VIID/logout"
        headers = self._get_auth_headers()
        self.session.post(url, headers=headers, timeout=30)
        self.access_token = None

    def _get_auth_headers(self):
        return {"Authorization": self.access_token} if self.access_token else {}

    def get_playback_url(self, video_id, client_ip, begin_time, end_time):
        url = f"{self.base_url}/VIID/vod/record/url"
        payload = {
            "CamCode": video_id,
            "ClientIp": client_ip,
            "BeginTime": begin_time.strftime("%Y-%m-%d %H:%M:%S"),
            "EndTime": end_time.strftime("%Y-%m-%d %H:%M:%S")
        }
        headers = self._get_auth_headers()
        resp = self.session.post(url, headers=headers, json=payload, timeout=300)
        resp.raise_for_status()
        data = resp.json()
        if data.get("ErrCode") != 0:
            raise Exception(f"回放查询失败: {data.get('ErrMsg', '未知错误')}")
        rtsp_url = data.get("Result", {}).get("URL")
        if not rtsp_url:
            server_info = data.get("Result", {}).get("VodSeverIP", {})
            path = data.get("Result", {}).get("URL")
            if server_info and path:
                server_ip = server_info.get("ServerIp")
                server_port = server_info.get("ServerPort")
                rtsp_url = f"rtsp://{server_ip}:{server_port}/{path}"
            else:
                raise Exception("回放查询成功但未返回有效的URL信息")
        return rtsp_url

    def build_player(self, num=1):
        url = f"{self.base_url}/VIID/live/player/build"
        headers = self._get_auth_headers()
        payload = {"Num": num}
        resp = self.session.post(url, headers=headers, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("ErrCode") != 0:
            raise Exception(f"注册播放通道失败: {data.get('ErrMsg')}")
        return True

    def start_live(self, video_id, stream_type=1):
        url = f"{self.base_url}/VIID/live/start"
        payload = {"CameraCode": video_id, "StreamType": stream_type}
        headers = self._get_auth_headers()
        resp = self.session.post(url, headers=headers, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("ErrCode") != 0:
            raise Exception(f"启动实况失败: {data.get('ErrMsg')}")
        result = data.get("Result", {})
        return result.get("RtspURL"), result.get("ChannelCode")

    def stop_live(self, channel_code):
        url = f"{self.base_url}/VIID/live/stop"
        headers = self._get_auth_headers()
        payload = {"ChannelCode": channel_code}
        self.session.post(url, headers=headers, json=payload, timeout=30)

    def release_player(self):
        url = f"{self.base_url}/VIID/live/player/release"
        headers = self._get_auth_headers()
        self.session.post(url, headers=headers, timeout=30)

# ================== 下载逻辑 ==================

def download_single_video_task(client, video_id, alarm_time, output_dir, client_ip, use_playback=True):
    try:
        if use_playback:
            start_time = alarm_time - timedelta(seconds=20)
            end_time = alarm_time + timedelta(seconds=20)
            rtsp_url = client.get_playback_url(video_id, client_ip, start_time, end_time)
        else:
            client.build_player(1)
            rtsp_url, channel_code = client.start_live(video_id, stream_type=1)

        output_file = f"video_{video_id}_{alarm_time.strftime('%Y%m%d_%H%M%S')}.mp4"
        output_path = os.path.join(output_dir, output_file)

        cmd = [
            "ffmpeg", "-y",
            "-rtsp_transport", "tcp",
            "-i", rtsp_url,
            "-c", "copy",
            "-an",
            "-max_muxing_queue_size", "9999",
            "-flags", "+global_header",
            "-t", "40",
            output_path
        ]

        logger.info(f"开始下载 video_id={video_id}, 时间={alarm_time}")
        result = subprocess.run(cmd, timeout=300, capture_output=True, text=True)
        if result.returncode == 0:
            logger.info(f"下载成功 video_id={video_id}")
            return "success"
        else:
            logger.error(f"FFmpeg失败 video_id={video_id}: {result.stderr}")
            return "ffmpeg_error"
    except subprocess.TimeoutExpired:
        logger.warning(f"下载超时 video_id={video_id}")
        return "timeout"
    except Exception as e:
        logger.error(f"下载失败 video_id={video_id}: {e}")
        return "error"
    finally:
        if not use_playback:
            try:
                if 'channel_code' in locals():
                    client.stop_live(channel_code)
                client.release_player()
            except Exception as e:
                logger.warning(f"资源清理失败: {e}")

# def download_videos(alarm_file, base_url, username, password,
#                     output_dir=VIDEO_DIR, max_workers=6,
#                     use_playback=True, client_ip="192.168.11.9",
#                     progress_callback=None):
#     # 检查或安装 FFmpeg
#     ffmpeg_path = find_or_install_ffmpeg()
#     logger.info(f"使用FFmpeg: {ffmpeg_path}")
#
#     df = read_data_file(alarm_file)
#     if 'camera_info' not in df.columns or 'alarm_time' not in df.columns:
#         raise Exception("文件缺少必要的列 (alarm_time / camera_info)")
#
#     df['alarm_time'] = pd.to_datetime(df['alarm_time'])
#     df = df.assign(video_id=df['camera_info'].apply(extract_video_ids)).explode('video_id')
#     df = df.dropna(subset=['video_id'])
#     df['video_id'] = df['video_id'].astype(str)
#     df = df.drop_duplicates(subset=['video_id', 'alarm_time'])
#     os.makedirs(output_dir, exist_ok=True)
#
#     tasks = [
#         (row.video_id, row.alarm_time)
#         for row in df.itertuples()
#         if not should_skip_download(row.video_id, row.alarm_time, output_dir)
#     ]
#     skipped = len(df) - len(tasks)
#
#     client = UniviewClient(base_url, username, password)
#     client.login()
#
#     success, error = 0, 0
#     #with ThreadPoolExecutor(max_workers=min(max_workers, len(tasks))) as executor:
#     with ThreadPoolExecutor(max_workers=max_workers) as executor:
#     #with ThreadPoolExecutor(max_workers=os.cpu_count() * 1) as executor:
#         futures = {
#             executor.submit(download_single_video_task, client, vid, atime, output_dir, client_ip, use_playback): (vid, atime)
#             for vid, atime in tasks
#         }
#         for idx, future in enumerate(as_completed(futures), 1):
#             result = future.result()
#             if result == "success":
#                 success += 1
#             else:
#                 error += 1
#             if progress_callback:
#                 progress_callback(idx / len(futures))
#
#     client.logout()
#     return success, error, skipped

def download_videos(alarm_file, base_url, username, password,
                    output_dir=VIDEO_DIR, max_workers=8,
                    use_playback=True, client_ip="192.168.11.9",
                    progress_callback=None):
    # 检查或安装 FFmpeg
    ffmpeg_path = find_or_install_ffmpeg()
    logger.info(f"使用FFmpeg: {ffmpeg_path}")

    # 读取报警数据
    df = read_data_file(alarm_file)
    if 'camera_info' not in df.columns or 'alarm_time' not in df.columns:
        raise Exception("文件缺少必要的列 (alarm_time / camera_info)")

    # 解析 video_id 并规范化
    df['alarm_time'] = pd.to_datetime(df['alarm_time'])
    df = df.assign(video_id=df['camera_info'].apply(extract_video_ids)).explode('video_id')
    df = df.dropna(subset=['video_id'])
    df['video_id'] = df['video_id'].astype(str)

    # === 三秒内去重逻辑 ===
    df = df.sort_values(['video_id', 'alarm_time'])

    def drop_nearby_alarms(group, threshold=pd.Timedelta(seconds=3)):
        time_diffs = group['alarm_time'].diff().fillna(pd.Timedelta(seconds=9999))
        return group[time_diffs >= threshold]

    df = df.groupby('video_id', group_keys=False).apply(drop_nearby_alarms)
    df = df.drop_duplicates(subset=['video_id', 'alarm_time'])

    # 创建输出目录
    os.makedirs(output_dir, exist_ok=True)

    # 构造下载任务列表
    tasks = [
        (row.video_id, row.alarm_time)
        for row in df.itertuples()
        if not should_skip_download(row.video_id, row.alarm_time, output_dir)
    ]
    skipped = len(df) - len(tasks)

    # 登录设备
    client = UniviewClient(base_url, username, password)
    client.login()

    success, error = 0, 0

    # 多线程下载
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(download_single_video_task, client, vid, atime, output_dir, client_ip, use_playback): (vid, atime)
            for vid, atime in tasks
        }

        for idx, future in enumerate(as_completed(futures), 1):
            result = future.result()
            if result == "success":
                success += 1
            else:
                error += 1

            if progress_callback:
                progress_callback(idx / len(futures))

    # 登出
    client.logout()
    return success, error, skipped




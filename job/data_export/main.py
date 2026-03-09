import os
import sys
from threading import Thread
import multiprocessing
import customtkinter as ctk
from tkcalendar import DateEntry
from tkinter import messagebox
from data_export import alarm_table, sensor_table, algorithm_data, wind_table,video_download
# 添加当前目录到路径
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# ====== 路径常量（兼容 Linux/Windows/麒麟）======
BASE_DIR = os.path.join(os.getcwd(), "total_data")
ALARM_DIR = os.path.join(BASE_DIR, "alarm_data")
VIDEO_DIR = os.path.join(BASE_DIR, "video_data")
ALGORITHM_DIR = os.path.join(BASE_DIR, "algorithm_data")
SENSOR_DIR = os.path.join(BASE_DIR, "sensor_data")

# 数据下载函数
def run_data_download(config_parser=None, tasks=None, progress_callback=None, status_callback=None):
    if not config_parser:
        return
    server_ip = config_parser.server_ip
    start_date = config_parser.start_date
    start_time = config_parser.start_time
    end_date = config_parser.end_date
    end_time = config_parser.end_time
    output_dir = config_parser.output_dir

    if not tasks:
        tasks = ["报警表", "风雨数据", "算法日志", "传感器"]

    download_tasks = {
        #"报警表": lambda: alarm_table.download(server_ip, start_date, start_time, end_date, end_time, output_dir),
        "报警表": lambda: alarm_table.download(server_ip, start_date, start_time, end_date, end_time,output_dir=ALARM_DIR),
        "风雨数据": lambda: wind_table.download(server_ip, start_date, start_time, end_date, end_time, output_dir=BASE_DIR),
        "算法日志": lambda: algorithm_data.download(server_ip, start_date, end_date, output_dir=ALGORITHM_DIR),
        "传感器": lambda: sensor_table.download(server_ip, start_date, end_date, output_dir),
    }

    total = len(tasks)
    for idx, task in enumerate(tasks, 1):
        if task not in download_tasks:
            continue
        if status_callback:
            status_callback(f"正在下载: {task}")
        try:
            download_tasks[task]()
        except Exception as e:
            print(f"{task} 下载失败：{e}")
        if progress_callback:
            progress_callback(idx / total)


class DownloadApp:
    def __init__(self, root):
        self.root = root
        self.root.title("宇视数据+视频下载工具")
        self.root.geometry("500x650")
        self.root.minsize(500, 500)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        # 延迟导入 video_download 避免循环导入
        try:
            global video_download
            from data_export import video_download
            self.video_download_available = True
        except ImportError as e:
            print(f"无法导入video_download模块: {e}")
            self.video_download_available = False

        self.create_widgets()

    def create_widgets(self):
        # 可滚动主框架
        self.scrollable_frame = ctk.CTkScrollableFrame(self.root, width=480, height=580)
        self.scrollable_frame.pack(padx=10, pady=10, fill="both", expand=True)

        row = 0
        # 服务器配置
        server_frame = ctk.CTkFrame(self.scrollable_frame)
        server_frame.pack(padx=10, pady=10, fill="x")

        row = 0
        ctk.CTkLabel(server_frame, text="数据服务器 IP:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.data_ip = ctk.CTkEntry(server_frame)
        self.data_ip.insert(0, "192.168.1.119")
        self.data_ip.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        ctk.CTkLabel(server_frame, text="NVR IP:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.nvr_ip = ctk.CTkEntry(server_frame)
        self.nvr_ip.insert(0, "192.168.1.80")
        self.nvr_ip.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        ctk.CTkLabel(server_frame, text="HTTP API 端口:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.http_port = ctk.CTkEntry(server_frame)
        self.http_port.insert(0, "8088")
        self.http_port.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        ctk.CTkLabel(server_frame, text="NVR 用户名:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.nvr_user = ctk.CTkEntry(server_frame)
        self.nvr_user.insert(0, "loadmin")
        self.nvr_user.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        ctk.CTkLabel(server_frame, text="NVR 密码:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.nvr_pass = ctk.CTkEntry(server_frame, show="*")
        self.nvr_pass.insert(0, "*Ab123456")
        self.nvr_pass.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        # 时间选择
        time_frame = ctk.CTkFrame(self.scrollable_frame)
        time_frame.pack(padx=10, pady=10, fill="x")
        row = 0

        ctk.CTkLabel(time_frame, text="起始日期:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.start_date = DateEntry(time_frame, date_pattern="yyyy-MM-dd")
        self.start_date.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        ctk.CTkLabel(time_frame, text="起始时间:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.start_time = ctk.CTkEntry(time_frame, justify="center")
        self.start_time.insert(0, "00:00:00")
        self.start_time.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        ctk.CTkLabel(time_frame, text="结束日期:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.end_date = DateEntry(time_frame, date_pattern="yyyy-MM-dd")
        self.end_date.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        ctk.CTkLabel(time_frame, text="结束时间:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        self.end_time = ctk.CTkEntry(time_frame, justify="center")
        self.end_time.insert(0, "23:59:59")
        self.end_time.grid(row=row, column=1, padx=5, pady=5)
        row += 1

        # 下载任务选择
        task_frame = ctk.CTkFrame(self.scrollable_frame)
        task_frame.pack(padx=10, pady=10, fill="x")
        row = 0

        self.task_vars = {
            "报警表": ctk.BooleanVar(value=True),
            "风雨数据": ctk.BooleanVar(value=True),
            "算法日志": ctk.BooleanVar(value=True),
            "传感器": ctk.BooleanVar(value=True),
            "视频下载": ctk.BooleanVar(value=True),
        }

        ctk.CTkLabel(task_frame, text="选择下载任务:").grid(row=row, column=0, sticky="w", padx=5, pady=5)
        row += 1
        for task, var in self.task_vars.items():
            state = "normal"
            if task == "视频下载" and not self.video_download_available:
                state = "disabled"
            ctk.CTkCheckBox(task_frame, text=task, variable=var, state=state).grid(row=row, column=0, sticky="w", padx=5, pady=5)
            row += 1

        # 状态和进度
        status_frame = ctk.CTkFrame(self.scrollable_frame)
        status_frame.pack(padx=10, pady=10, fill="x")

        self.status_label = ctk.CTkLabel(status_frame, text="准备就绪", fg_color=None, text_color="#00BFFF")
        self.status_label.pack(pady=5)

        self.progress = ctk.CTkProgressBar(status_frame, width=450)
        self.progress.set(0)
        self.progress.pack(pady=10)

        # 开始下载按钮固定在窗口底部
        self.start_button = ctk.CTkButton(self.root, text="开始下载", command=self.start_download,
                                          fg_color="#4CAF50", hover_color="#45a049")
        self.start_button.pack(pady=10, side="bottom")

    # ---------- 以下逻辑保持原样 ----------
    def start_download(self):
        tasks = [k for k, v in self.task_vars.items() if v.get()]
        if not tasks:
            messagebox.showerror("错误", "请选择至少一个下载任务")
            return

        if "视频下载" in tasks and not self.video_download_available:
            messagebox.showerror("错误", "视频下载模块不可用，请检查video_download.py文件是否存在")
            return

        data_ip = self.data_ip.get().strip()
        nvr_ip = self.nvr_ip.get().strip()
        http_port = self.http_port.get().strip()
        nvr_user = self.nvr_user.get().strip()
        nvr_pass = self.nvr_pass.get().strip()
        start_date = self.start_date.get_date().strftime("%Y-%m-%d")
        start_time = self.start_time.get().strip() or "00:00:00"
        end_date = self.end_date.get_date().strftime("%Y-%m-%d")
        end_time = self.end_time.get().strip() or "23:59:59"

        if not data_ip or not nvr_ip:
            messagebox.showerror("错误", "请填写数据服务器和NVR IP")
            return

        self.start_button.configure(state="disabled")
        self.progress.set(0)
        self.update_status("准备开始下载...")

        Thread(
            target=self.run_all_tasks,
            args=(tasks, data_ip, nvr_ip, http_port, nvr_user, nvr_pass, start_date, end_date, start_time, end_time),
            daemon=True
        ).start()

    def run_all_tasks(self, tasks, data_ip, nvr_ip, http_port, nvr_user, nvr_pass, start_date, end_date, start_time, end_time):
        total_tasks = len(tasks)
        completed = 0

        data_tasks = [t for t in tasks if t != "视频下载"]
        if data_tasks:
            class Config:
                def __init__(self):
                    self.server_ip = data_ip
                    self.start_date = start_date
                    self.start_time = start_time
                    self.end_date = end_date
                    self.end_time = end_time
                    self.output_dir = os.getcwd()
            try:
                run_data_download(
                    Config(),
                    data_tasks,
                    progress_callback=lambda v: self.update_progress(completed + v, total_tasks),
                    status_callback=self.update_status
                )
            except Exception as e:
                self.update_status(f"数据下载失败: {e}")
                messagebox.showerror("错误", f"数据下载失败: {e}")
            completed += len(data_tasks)
            self.update_progress(completed, total_tasks)

        if "视频下载" in tasks:
            self.update_status("正在准备视频下载...")
            alarm_file = self.auto_get_file()
            if not alarm_file:
                self.update_status("视频下载失败: 未找到CSV/Excel文件")
                messagebox.showerror("错误", "未找到 CSV/Excel 文件用于视频下载")
            else:
                try:
                    self.update_status("正在下载视频...")
                    base_url = f"http://{nvr_ip}:{http_port}"
                    from data_export import video_download

                    success, error, skipped = video_download.download_videos(
                        alarm_file=alarm_file,
                        base_url=base_url,
                        username=nvr_user,
                        password=nvr_pass,
                        output_dir=VIDEO_DIR,
                        max_workers=6,
                        use_playback=True,
                        client_ip=data_ip,
                        progress_callback=lambda v: self.update_progress(completed + v, total_tasks)
                    )

                    self.update_status(f"视频下载完成: 成功{success}个, 失败{error}个, 跳过{skipped}个")
                except Exception as e:
                    self.update_status(f"视频下载失败: {e}")
                    messagebox.showerror("错误", f"视频下载失败: {e}")
                completed += 1
                self.update_progress(completed, total_tasks)

        self.update_status("所有下载任务完成！")
        messagebox.showinfo("完成", "所有下载任务完成！")
        self.start_button.configure(state="normal")

    def update_progress(self, completed_tasks, total_tasks):
        progress_value = completed_tasks / total_tasks
        self.progress.set(progress_value)

    def update_status(self, message):
        self.status_label.configure(text=message)

    @staticmethod
    def auto_get_file():
        video_dir = os.path.join(os.getcwd(), "./total_data/alarm_data")
        if not os.path.exists(video_dir):
            return None
        for file_name in os.listdir(video_dir):
            if file_name.endswith(('.csv', '.xlsx', '.xls')):
                return os.path.join(video_dir, file_name)
        return None


if __name__ == "__main__":
    multiprocessing.freeze_support()
    root = ctk.CTk()
    app = DownloadApp(root)
    root.mainloop()

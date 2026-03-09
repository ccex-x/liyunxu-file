from pathlib import Path, PurePosixPath
import pandas as pd
import logging
from data_export.utils import sftp_utils
import os


def download(server_ip, start_date, end_date, output_dir, password=None, quiet=True):
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)

    try:
        sftp = sftp_utils.SFTP(host=server_ip, timeout=60)

        # 远程路径（必须使用 Linux 格式）
        remote_log_dir = PurePosixPath("/mnt/yidian/yd_algo/data/log/")

        # 本地输出目录 - 创建 total_data/algorithm_data 子目录
        local_output_dir = Path(output_dir) / "total_data" / "algorithm_data"
        local_output_dir.mkdir(parents=True, exist_ok=True)

        day_list = pd.date_range(start_date, end_date, freq='D').strftime('%Y-%m-%d').tolist()

        # 检查远程目录是否存在
        valid_days = []
        for day in day_list:
            remote_day_path = remote_log_dir / day
            if sftp.exists(str(remote_day_path)):
                valid_days.append(day)
                print(f"✅ 远程目录存在: {remote_day_path}")
            else:
                print(f"❌ 远程目录不存在: {remote_day_path}")

        if not valid_days:
            logger.warning("没有可用的日志文件！")
            return

        # 按每5天分组处理
        group_size = 5
        day_groups = [valid_days[i:i + group_size] for i in range(0, len(valid_days), group_size)]

        downloaded_files = []

        for i, day_group in enumerate(day_groups):
            group_start = day_group[0]
            group_end = day_group[-1]

            # 构造压缩包名称
            tar_file = f"{group_start}_{group_end}.log.tar.gz"
            remote_tar_path = str(remote_log_dir / tar_file)
            local_tar_path = local_output_dir / tar_file

            # 构造压缩命令
            if password:
                ssh_cmd = f"""
                    cd {remote_log_dir} && 
                    tar zcvf - {" ".join(day_group)} | 
                    openssl enc -e -aes256 -salt -pbkdf2 -iter 10000 -pass pass:{password} -out {remote_tar_path}
                """
            else:
                ssh_cmd = f"""
                    cd {remote_log_dir} && 
                    tar zcvf {remote_tar_path} {" ".join(day_group)}
                """

            # 执行远程压缩
            logger.info(f"正在压缩第 {i + 1}/{len(day_groups)} 组日志: {group_start} 到 {group_end}")
            sftp.ssh_exec_command(ssh_cmd, quiet=quiet)

            # 下载到本地
            logger.info(f"正在下载第 {i + 1}/{len(day_groups)} 组日志")
            sftp.sft_get_file(remote_tar_path, str(local_tar_path), quiet=False)
            downloaded_files.append(local_tar_path)

            # 删除远程压缩包
            sftp.ssh_exec_command(f"rm {remote_tar_path}", quiet=quiet)
            logger.info(f"✅ 第 {i + 1}/{len(day_groups)} 组日志处理完成")

        logger.info(f"✅ 所有日志下载完成！文件保存在: {local_output_dir}")
        logger.info(f"下载的文件列表: {[f.name for f in downloaded_files]}")

    except Exception as e:
        logger.error(f"❌ 下载失败: {e}", exc_info=True)

    finally:
        try:
            sftp.close()
        except Exception as e:
            logger.warning(f"❌ SFTP 关闭失败: {e}")
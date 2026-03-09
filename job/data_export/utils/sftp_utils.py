import os
import stat
import traceback
from pathlib import Path

import paramiko
from loguru import logger
from tqdm import tqdm


class TqdmWrap(tqdm):
    def view_bar(self, a, b):
        self.ascii = ' ━'
        self.colour = 'green'
        self.ncols = 100
        self.bar_format = '{desc}: {percentage:3.0f}% ' \
                          '{bar} {n_fmt}/{total_fmt} ' \
                          '[{elapsed}<{remaining}, {rate_fmt}{postfix}]'
        self.total = int(b)
        self.update(int(a - self.n))  # update pbar with increment


class SFTP:
    def __init__(self, host, port=22, username="root", password="QWE@qwe123.", timeout=3000):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.timeout = timeout

        self._ssh_client = paramiko.SSHClient()
        self._ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self._ssh_client.connect(self.host, self.port, self.username, self.password,
                                 timeout=self.timeout, compress=True)
        self._sftp = self._ssh_client.open_sftp()

    def close(self):
        self._ssh_client.close()
        self._sftp.close()

    def exists(self, remote_file_path):
        try:
            self._sftp.stat(str(remote_file_path))
            return True
        except BaseException:
            return False

    def ssh_exec_command(self, cmd, quiet=True):
        """
        使用ssh连接远程服务器执行命令
        :param cmd: 执行的命令
        :param quiet
        :return: dict
        """
        stdin, stdout, stderr = self._ssh_client.exec_command(cmd, get_pty=False, timeout=self.timeout)  # 执行命令

        ssh_log = []
        while True:
            stdout_lines = stdout.readlines()
            stderr_lines = stderr.readlines()
            if not stdout_lines:
                break
            else:
                ssh_log.extend([line for line in stdout_lines])
            if not stderr_lines:
                break
            ssh_log.extend([line for line in stderr_lines])
        if not quiet:
            logger.info("".join(ssh_log))

        return "".join(ssh_log).strip()

    def sft_get_file(self, remote_file, local_filepath, quiet=True):
        if quiet:
            self._sftp.get(remote_file, local_filepath)
        else:
            with TqdmWrap(ascii=True, unit='b', unit_scale=True) as pbar:
                pbar.set_description(f"Download {os.path.basename(remote_file)}")
                self._sftp.get(remote_file, local_filepath, callback=pbar.view_bar)

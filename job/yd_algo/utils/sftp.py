import os
import paramiko
import traceback

from loguru import logger


class SFTP(object):
    def __init__(self, host, port=22, username=None, password=None, timeout=30):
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
            self._sftp.stat(remote_file_path)
            return True
        except:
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

    def sftp_put(self, remote_dir, local_files, quiet=True):
        """上传文件列表到远程目录remote_dir"""
        try:
            self._sftp.stat(remote_dir)
        except BaseException:
            self.ssh_exec_command(f"mkdir -p {remote_dir}", quiet=quiet)

        try:
            if remote_dir[-1] == "/":
                remote_dir = remote_dir[0:-1]

            for local_file in local_files:
                fn = os.path.basename(local_file)
                remote_fn = os.path.join(remote_dir, fn)
                if os.path.isdir(local_file):
                    self.sftp_put(remote_fn, [os.path.join(local_file, _fn)
                                              for _fn in os.listdir(local_file)], quiet=quiet)
                else:
                    cnt = 1
                    # 某些系统有未知问题，文件初次上传不成功
                    while cnt <= 2:
                        try:
                            if not quiet:
                                logger.info(local_file)
                            if not self.exists(remote_fn):
                                self.ssh_exec_command(f"touch {remote_fn}", quiet=quiet)
                            self._sftp.put(local_file, remote_fn)
                            break
                        except Exception as e:
                            logger.error(f"{fn}传输失败: {e}, 重试{cnt}次")
                            cnt += 1
        except BaseException:
            logger.error('sftp failed.\n')
            logger.error(traceback.format_exc())

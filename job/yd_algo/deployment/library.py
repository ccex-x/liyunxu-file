import os
import time

import requests
from loguru import logger

from yd_algo.deployment import config_center
from yd_algo.utils import sftp


def get_online_groups(group_range=None):
    if group_range is None:
        group_range = set()

    group_ip_query_cmd = 'select ip from group_controller where status = 0'
    group_ip_data = config_center.mysql.query(group_ip_query_cmd)

    if group_ip_data.empty:
        logger.error(f"未查询到在线的一体机设备，请检查网络！")
        time.sleep(5)
        return set()

    online_groups = group_ip_data["ip"].tolist()
    if len(group_range) == 0:
        return set(online_groups)

    group_set = set(online_groups) if len(group_range) == 0 else set(online_groups).intersection(group_range)
    logger.debug(f'group_set: {group_set}')
    return group_set


def operate_edge_algo_server(group_ip, action="is-active", timeout=30):
    _sftp = sftp.SFTP(host=group_ip, username="root", password="root", port=22, timeout=timeout)
    status_res = _sftp.ssh_exec_command(cmd=f"systemctl {action} yd_algo.service", quiet=False)
    _sftp.close()

    return status_res


def supervisor_operate(action, process_name=None, host=None):
    if host is None:
        host = get_server_ip(process_name)

    port = 5000
    if process_name == "yd_algo1":
        port = 5004
        process_name = "yd_algo"
    elif process_name == "yd_algo2":
        port = 5005
        process_name = "yd_algo"
    elif process_name in {"dispatch", "dispatch_bak", "nginx"}:
        port = 5006

    supervisor_url = f"http://{host}:{port}/yd_algo/supervisor"
    headers = {'Content-Type': 'application/json'}
    rsp = requests.post(supervisor_url, json={"operation": action, "process_name": process_name}, headers=headers)

    if rsp.json().get("code") != 200:
        raise Exception(f"{process_name}服务操作异常: {rsp.json().get('msg')}")

    if action == "status":
        return rsp.json().get("msg")

    return rsp.json().get("result")


def server_execute(cmd, process_name=None, host=None):
    port = 5000
    if process_name == "yd_algo1":
        port = 5004
    elif process_name == "yd_algo2":
        port = 5005
    elif process_name == "dispatch":
        port = 5006

    if host is None:
        host = get_server_ip(process_name)

    supervisor_url = f"http://{host}:{port}/yd_algo/execute"
    headers = {'Content-Type': 'application/json'}
    rsp = requests.post(supervisor_url, json={"cmd": cmd}, headers=headers)

    if rsp.json().get("code") != 200:
        raise Exception(f"{process_name}服务, {cmd}命令操作异常: {rsp.json().get('msg')}")

    return rsp.json().get("msg")


def get_yd_algo_status():
    logger.info(f"获取算法服务运行状态...")
    status1 = supervisor_operate("status", "yd_algo1")
    status2 = supervisor_operate("status", "yd_algo2")
    status3 = supervisor_operate("status", "dispatch")
    status4 = supervisor_operate("status", "dispatch_bak")
    status5 = supervisor_operate("status", "nginx")

    return {"yd_algo1": status1, "yd_algo2": status2, "dispatch": status3, "dispatch_bak": status4, "nginx": status5}


def reload_yd_algo():
    logger.info(f"将nginx所有检测请求切换给yd_algo2容器")
    cmd = ["cp", "config/nginx/nginx2.conf", "/etc/nginx/nginx.conf"]
    server_execute(cmd, process_name="dispatch")
    _replace_ip = get_server_ip(process_name="yd_algo2")
    cmd = ["sed", "-i", f"s/yd_algo2/{_replace_ip}/", "/etc/nginx/nginx.conf"]
    server_execute(cmd, process_name="dispatch")
    cmd = ["nginx", "-s", "reload"]
    server_execute(cmd, process_name="dispatch")

    logger.info(f"重启yd_algo1容器")
    time.sleep(2)
    supervisor_operate(action="stop", process_name="yd_algo1")
    time.sleep(2)
    supervisor_operate(action="start", process_name="yd_algo1")
    time.sleep(5)

    logger.info(f"将nginx所有检测请求切换给yd_algo1容器")
    cmd = ["cp", "config/nginx/nginx1.conf", "/etc/nginx/nginx.conf"]
    server_execute(cmd, process_name="dispatch")
    _replace_ip = get_server_ip(process_name="yd_algo1")
    cmd = ["sed", "-i", f"s/yd_algo1/{_replace_ip}/", "/etc/nginx/nginx.conf"]
    server_execute(cmd, process_name="dispatch")
    cmd = ["nginx", "-s", "reload"]
    server_execute(cmd, process_name="dispatch")

    logger.info(f"重启yd_algo2容器")
    time.sleep(2)
    supervisor_operate(action="stop", process_name="yd_algo2")
    time.sleep(2)
    supervisor_operate(action="start", process_name="yd_algo2")
    time.sleep(5)

    logger.info(f"恢复nginx对yd_algo1容器与yd_algo2容器的负载均衡")
    cmd = ["cp", "config/nginx/nginx.conf", "/etc/nginx/nginx.conf"]
    server_execute(cmd, process_name="dispatch")
    _replace_ip = get_server_ip(process_name="yd_algo1")
    cmd = ["sed", "-i", f"s/yd_algo1/{_replace_ip}/", "/etc/nginx/nginx.conf"]
    server_execute(cmd, process_name="dispatch")
    _replace_ip = get_server_ip(process_name="yd_algo2")
    cmd = ["sed", "-i", f"s/yd_algo2/{_replace_ip}/", "/etc/nginx/nginx.conf"]
    server_execute(cmd, process_name="dispatch")
    cmd = ["nginx", "-s", "reload"]
    server_execute(cmd, process_name="dispatch")


def deploy_config(_config_path, group_ip_lst=None):
    if group_ip_lst is None or group_ip_lst == []:
        group_ip_lst = get_online_groups()

    for _group_ip in group_ip_lst:
        try:
            _sftp = sftp.SFTP(host=_group_ip, username="root", password="root", port=22)
            _sftp.ssh_exec_command("rm -rf /mnt/userandup/yd_algo/config/*")
            _sftp.sftp_put("/mnt/userandup/yd_algo/config/", [_config_path], quiet=False)
            _sftp.close()
        except Exception as e:
            logger.warning(f"一体机{_group_ip}配置更新失败：{e}")


def get_server_ip(process_name):
    if process_name.startswith("dispatch") or process_name == "nginx":
        process_name = "dispatch"

    _container_ip = os.environ.get(process_name)

    if _container_ip is None:
        return os.environ.get("server_ip")

    return _container_ip


def set_version():
    with open('version.txt', 'w') as f:
        f.write(get_version())


def get_version(group_ip=None):
    if group_ip is None:
        return os.environ.get("ALGO_VERSION")

    try:
        _sftp = sftp.SFTP(host=group_ip, username="root", password="root", port=22)
        group_cmd = "cat /mnt/yidian/yd_algo/version.txt"
        logger.info(f"查询一体机算法版本: {group_cmd}")
        version = _sftp.ssh_exec_command(group_cmd, quiet=False)
        logger.info(f"version: {version}")
        _sftp.close()
    except Exception as e:
        logger.error(f"一体机{group_ip}算法服务版本号获取异常：{e}")
        return

    return version


# def get_running_yd_algo_task_id():
#     active_tasks = celery_app.control.inspect().active()
#
#     # 检查特定任务是否在执行
#     task_id = 'yd_algo'
#     is_running = {task_id in task['id'] for worker_tasks in active_tasks.values() for task in worker_tasks if }
#     print(f"Task {task_id} is running: {is_running}")
import logging
import os
import time
import traceback
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from loguru import logger
import pandas as pd
from celery import Celery
from celery.signals import setup_logging
from werkzeug.utils import secure_filename

from yd_algo.data_process import calculate_device_info
from yd_algo.deployment.library import get_version
from yd_algo.data_process.auto_init_std import auto_search_normal_data, compare_std_by_abs_dev
from yd_algo.data_process.calculate_device_info import compute_moving_std
from yd_algo.data_process.export_data import ExportData
from yd_algo.deployment import config_center
from yd_algo.deployment import library
from yd_algo.deployment.self_learning import get_uid_data, process_train_data, get_marked_label_data_by_uid
from yd_algo.train import Trainer
from yd_algo.utils import sftp
from yd_algo.utils.log import InterceptHandler
from yd_algo.utils.math import cosine_similarity_matrix
from yd_algo.utils.time import any_datetime_to_utc, time_diff, current_date, current_time, add_time_to_timestamp

if not config_center.init_success:
    config_center.init(mode="deploy", _data_dir="data", logger_prefix="deploy")

celery_app = Celery('deploy', broker=config_center.redis_url, backend=config_center.redis_url)
# celery_app.conf.broker_connection_max_retries = 1 # 设置broker重连次数
celery_app.conf.broker_connection_retry_on_startup = True
celery_app.conf.result_expires = timedelta(minutes=10)
celery_app.conf.task_routes = {
    'yd_algo.deployment.tasks.export_data_task': {'queue': 'default'},
    'yd_algo.deployment.tasks.train_task': {'queue': 'default'},
    'yd_algo.deployment.tasks.self_learn': {'queue': 'default'},
    'yd_algo.deployment.tasks.receive_and_decompress': {'queue': 'default'},
    'yd_algo.deployment.tasks.package_project': {'queue': 'default'},
    'yd_algo.deployment.tasks.deploy_callback': {'queue': 'default'},
    'yd_algo.deployment.tasks.restart_dispatch_and_yd_algo': {'queue': 'default'},
    'yd_algo.deployment.tasks.restart_dispatch': {'queue': 'default'},
    'yd_algo.deployment.tasks.restart_yd_algo': {'queue': 'default'},
    'yd_algo.deployment.tasks.restart_edge_server': {'queue': 'default'},
    # 'yd_algo.deployment.tasks.periodic_update': {'queue': 'default'},
    'yd_algo.deployment.tasks.check_to_update': {'queue': 'pool_queue'},
    'yd_algo.deployment.tasks.update_device_info': {'queue': 'pool_queue'},
    'yd_algo.deployment.tasks.deploy_code_to_edge': {'queue': 'pool_queue'},
    'yd_algo.deployment.tasks.restart_edge': {'queue': 'pool_queue'},
    'yd_algo.deployment.tasks.model_deploy_callback': {'queue': 'default'},
    'yd_algo.deployment.tasks.deploy_model': {'queue': 'pool_queue'},
    "yd_algo.deployment.tasks.init_edge": {'queue': 'pool_queue'},
}


# celery_app.conf.beat_schedule = {
#     'daily-check-device-info': {
#         'task': 'yd_algo.deployment.tasks.periodic_update',
#         "schedule": crontab(hour='2', minute='0'),
#  #       'schedule': 30,
# }
# }


@setup_logging.connect
def setup_logging(*args, **kwargs):
    logging.root.handlers = [InterceptHandler()]
    logging.root.setLevel("INFO")
    if not config_center.init_success:
        config_center.init(mode="deploy", _data_dir="data", logger_prefix="deploy")


@celery_app.task(time_limit=2000)
def package_project():
    project_dir_name = os.path.basename(config_center.project_dir)
    os.system(f"rm -rf /tmp/{project_dir_name}")
    os.system(f"cp -rf {config_center.project_dir} /tmp/")
    os.system(f"rm -rf /tmp/{project_dir_name}/tests/ /tmp/{project_dir_name}/data/")
    os.system(f"rm -rf /tmp/{project_dir_name}/.git /tmp/{project_dir_name}/.idea")
    os.system(f"mkdir -p /tmp/{project_dir_name}/data/config")
    os.system(f"cp -rf {config_center.project_dir}/data/config/deploy.yml /tmp/{project_dir_name}/data/config/")
    os.system(f"cp -rf {config_center.project_dir}/data/model /tmp/{project_dir_name}/data/")
    os.system(f"cd /tmp/ && tar zcvf /tmp/{project_dir_name}.tar.gz {project_dir_name}")


@celery_app.task(time_limit=2000)
def deploy_code_to_edge(project_dir_name, group_ip):
    try:
        _sftp = sftp.SFTP(host=group_ip, username="root", password="root", port=22)
        logger.info(f"Starting to deploy code to {group_ip}")
        _sftp.ssh_exec_command(cmd="rm -rf /mnt/yidian/yd_algo", quiet=False)
        _sftp.sftp_put("/mnt/yidian/", [f"/tmp/{project_dir_name}.tar.gz"], quiet=False)

        _sftp.ssh_exec_command(cmd=f"cd /mnt/yidian/ && tar zxvf {project_dir_name}.tar.gz", quiet=False)
        _sftp.ssh_exec_command(cmd=f"mv /mnt/yidian/{project_dir_name}.tar.gz /tmp/", quiet=False)
        # TODO: userandup磁盘空间不足也有可能会状态显示成功，但实际没有正常运行
        _sftp.ssh_exec_command(cmd="mkdir -p /mnt/userandup/yd_algo/log", quiet=False)
        _sftp.ssh_exec_command(cmd="mv /mnt/userandup/yd_algo/log /mnt/userandup/log1", quiet=False)
        _sftp.ssh_exec_command(cmd="rm -rf /mnt/userandup/yd_algo", quiet=False)
        _sftp.ssh_exec_command(cmd="mkdir -p /mnt/userandup/yd_algo", quiet=False)
        _sftp.ssh_exec_command(cmd="mv /mnt/yidian/yd_algo/data/* /mnt/userandup/yd_algo/", quiet=False)
        _sftp.ssh_exec_command(cmd="mv /mnt/userandup/log1 /mnt/userandup/yd_algo/log", quiet=False)
        _sftp.ssh_exec_command(cmd="rm -rf /mnt/yidian/yd_algo/data", quiet=False)

        # 启动一体机算法服务
        _sftp.ssh_exec_command(cmd="/bin/bash /mnt/yidian/yd_algo/bin/deploy.sh", quiet=False)
        _sftp.close()
    except Exception as e:
        logger.error(f"设备{group_ip}连接异常: {e}")
        return {"group_ip": group_ip, "status": "failed"}

    return {"group_ip": group_ip, "status": "success"}


@celery_app.task(time_limit=2000)
def deploy_callback(result):
    logger.info(f"result: {result}")
    data = {"failList": [], "successList": []}
    version = get_version()
    for group_status in result:
        msg = {"groupIp": group_status["group_ip"], "version": version}
        if group_status["status"] == "failed":
            data["failList"].append(msg)
        if group_status["status"] == "success":
            data["successList"].append(msg)

    config_center.request_class.deploy_callback(data)


@celery_app.task(time_limit=2000)
def export_data_task(task_id=None):
    if task_id is None:
        task_id = ""
    try:
        export_data = ExportData()
        query_lst = export_data.export_query_lst()

        clear_cmd = f"rm -rf {export_data.save_dir}"
        logger.info(f"删除打标数据目录: {clear_cmd}")
        os.system(clear_cmd)
        no_data = export_data.save_query_data(_query_list=query_lst)

        data = {"exportId": task_id, "code": 200, "msg": f"打标数据导出完成"}
        if no_data:
            data = {"exportId": task_id, "code": 300,
                    "msg": f"未查询到设备数据，请检查打标时间段是否存在数据或更换打标时间段重试！"}
        logger.info(data)
        config_center.request_class.export_callback(data)
    except BaseException as e:
        logger.error(f"导出数据任务提交失败, 错误信息: {e}")
        data = {"exportId": task_id, "code": 300, "msg": f"打标数据导出失败：{e}"}
        config_center.request_class.export_callback(data)


@celery_app.task(time_limit=2000)
def train_task(task_id=None):
    if task_id is None:
        task_id = current_time()

    train_id = f"basic_train_{task_id}"
    callback_data = {"trainId": train_id, "code": 200, "sensorModel": ""}
    try:
        logger.info(f"开始训练模型, train_id: {train_id}")
        trainer = Trainer(_data_dir=config_center.data_dir, _model_suffix=task_id)
        train_data = trainer.train()

        trainer.save_to_mysql(train_data)
        callback_data["sensorModel"] = trainer.model_name
        callback_data["msg"] = f"模型训练完成: {trainer.model_name}"
        logger.info(callback_data)
    except BaseException as e:
        logger.error(f"训练任务{train_id}提交失败, 错误信息: {e}")
        # 等待2秒再回传给后端接口
        time.sleep(2)
        callback_data["msg"] = f"模型训练失败：{e}"
        callback_data["code"] = 300
        traceback.print_exc()

    config_center.request_class.train_callback(callback_data)


@celery_app.task(time_limit=2000)
def receive_and_decompress(task_id, file_name, file_content, delete_exist_data):
    tmp_upload_dir = "data/tmp"

    filename = secure_filename(file_name)
    Path(tmp_upload_dir).mkdir(parents=True, exist_ok=True)
    train_zip_path = os.path.join(tmp_upload_dir, filename)
    with open(train_zip_path, "wb") as f:
        f.write(file_content)

    today = datetime.today().strftime("%Y-%m-%d")
    decrypt_folder = os.path.abspath(f"data/mark_label/{today}")
    if delete_exist_data:
        # 默认删除先前上传的数据
        logger.info(f"删除先前解压的数据：{decrypt_folder}")
        os.system(f"rm -rf {decrypt_folder}")
    # 解压文件
    Path(decrypt_folder).mkdir(parents=True, exist_ok=True)
    logger.info(f"task_id: {task_id}, 解压训练数据：{train_zip_path}")
    with zipfile.ZipFile(train_zip_path, 'r') as zip_ref:
        for entry in zip_ref.infolist():
            if entry.file_size != 0:  # 文件大小不为 0 表示是文件
                # 假设压缩时所有文件均在第一层
                entry.filename = os.path.basename(entry.filename)
                # 提取文件并忽略目录结构
                zip_ref.extract(entry, decrypt_folder)

    return task_id


@celery_app.task(time_limit=300)
def restart_dispatch_and_yd_algo():
    logger.info(f"重启dispatch服务与yd_algo服务")

    restart_dispatch()
    restart_yd_algo()


@celery_app.task(time_limit=300)
def restart_dispatch():
    logger.info(f"重启dispatch服务")
    logger.info(f"查看dispatch服务运行状态...")
    status1 = library.supervisor_operate("status", "dispatch")
    logger.info(f"查看dispatch_bak服务运行状态...")
    status2 = library.supervisor_operate("status", "dispatch_bak")

    if status1 != "RUNNING" and status2 == "RUNNING":
        library.supervisor_operate("start", "dispatch")
        time.sleep(8)
        library.supervisor_operate("stop", "dispatch_bak")

    if status1 == "RUNNING" and status2 != "RUNNING":
        library.supervisor_operate("start", "dispatch_bak")
        time.sleep(8)
        library.supervisor_operate("stop", "dispatch")

    if status1 in {"STOPPED", "STOPPING"} and status2 in {"STOPPED", "STOPPING"}:
        logger.info(f"启动dispatch服务...")
        library.supervisor_operate(action="start", process_name="dispatch")
        library.supervisor_operate(action="stop", process_name="dispatch_bak")


@celery_app.task(time_limit=300)
def restart_yd_algo(restart: bool = True):
    if restart:
        logger.info(f"重启yd_algo1服务与yd_algo2服务")
        logger.info(f"将nginx所有检测请求切换给yd_algo2容器")
        cmd = ["cp", "config/nginx/nginx2.conf", "/etc/nginx/nginx.conf"]
        library.server_execute(cmd, process_name="dispatch")
        _replace_ip = library.get_server_ip(process_name="yd_algo2")
        cmd = ["sed", "-i", f"s/yd_algo2/{_replace_ip}/", "/etc/nginx/nginx.conf"]
        library.server_execute(cmd, process_name="dispatch")
        cmd = ["nginx", "-s", "reload"]
        library.server_execute(cmd, process_name="dispatch")

        logger.info(f"重启yd_algo1算法服务")
        time.sleep(2)
        library.supervisor_operate(action="stop", process_name="yd_algo1")
        time.sleep(2)
        library.supervisor_operate(action="start", process_name="yd_algo1")
        time.sleep(5)

        logger.info(f"将nginx所有检测请求切换给yd_algo1容器")
        cmd = ["cp", "config/nginx/nginx1.conf", "/etc/nginx/nginx.conf"]
        library.server_execute(cmd, process_name="dispatch")
        _replace_ip = library.get_server_ip(process_name="yd_algo1")
        cmd = ["sed", "-i", f"s/yd_algo1/{_replace_ip}/", "/etc/nginx/nginx.conf"]
        library.server_execute(cmd, process_name="dispatch")
        cmd = ["nginx", "-s", "reload"]
        library.server_execute(cmd, process_name="dispatch")

        logger.info(f"重启yd_algo2算法服务")
        time.sleep(2)
        library.supervisor_operate(action="stop", process_name="yd_algo2")
        time.sleep(2)
        library.supervisor_operate(action="start", process_name="yd_algo2")
        time.sleep(5)

        logger.info(f"恢复nginx对yd_algo1容器与yd_algo2容器的负载均衡")
        cmd = ["cp", "config/nginx/nginx.conf", "/etc/nginx/nginx.conf"]
        library.server_execute(cmd, process_name="dispatch")
        _replace_ip = library.get_server_ip(process_name="yd_algo1")
        cmd = ["sed", "-i", f"s/yd_algo1/{_replace_ip}/", "/etc/nginx/nginx.conf"]
        library.server_execute(cmd, process_name="dispatch")
        _replace_ip = library.get_server_ip(process_name="yd_algo2")
        cmd = ["sed", "-i", f"s/yd_algo2/{_replace_ip}/", "/etc/nginx/nginx.conf"]
        library.server_execute(cmd, process_name="dispatch")
        cmd = ["nginx", "-s", "reload"]
        library.server_execute(cmd, process_name="dispatch")


@celery_app.task(time_limit=2000)
def init_edge(group_ip, search_time, min_time=20, window_size="1min", min_samples=None):
    minutes = int(search_time)
    seconds = (search_time - minutes) * 60

    end_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S CST")
    start_time = add_time_to_timestamp(end_time, minutes=-minutes, seconds=-seconds,
                                       format_str='%Y-%m-%d %H:%M:%S CST')

    utc_start_time = any_datetime_to_utc(start_time)
    utc_end_time = any_datetime_to_utc(end_time)

    base_query_cmd = f"""SELECT * FROM "{"Group_" + group_ip.replace(".", "_").replace(".", "_")}" where time >= '{utc_start_time}' and time <= '{utc_end_time}'"""
    query_data = config_center.influxdb.query(base_query_cmd)
    if query_data.empty:
        msg = f"设备{group_ip}在时间段{start_time}-{end_time}内暂无可用数据, 跳过本次更新"
        logger.error(msg)
        raise Exception(msg)
    query_data["timestamp"] = pd.to_datetime(query_data["time"], format='mixed')
    query_data.sort_values(by="timestamp", ascending=True, inplace=True)
    total_seconds = time_diff(query_data["time"][0], query_data["time"].values[-1], format_str="%Y-%m-%dT%H:%M:%S.%fZ")
    logger.info(f"total_minutes: {total_seconds / 60}")
    if total_seconds / 60 < min_time:
        msg = f"一体机{group_ip}近{search_time}分钟传感器数据不足{min_time}分钟({total_seconds / 60:.3f}), 跳过本次更新: {base_query_cmd}"
        logger.error(msg)
        raise Exception(msg)

    query_data["group_ip"] = group_ip

    normal_data = auto_search_normal_data(query_data, window_size=window_size, min_samples=min_samples)
    if normal_data.empty:
        msg = "静止数据搜索为空，请检查每分钟传感器数据量是否足够40条！"
        logger.error(msg)
        raise Exception(msg)
    edge_std = compute_moving_std(normal_data, window_size=window_size, min_samples=min_samples)

    raw_std = config_center.mysql.query(f"select * from yd_algo_device_info where group_ip = '{group_ip}'")
    _update_std = compare_std_by_abs_dev(raw_std, edge_std)

    if _update_std:
        tb_name = "yd_algo_device_info"
        table_exists = not config_center.mysql.query(f"show tables like '{tb_name}'").empty
        if table_exists:
            config_center.mysql.delete(f"DELETE FROM {tb_name} where group_ip = '{group_ip}'")
            logger.info(f"更新九轴标准差到设备{group_ip}")
        edge_std.to_sql(name=tb_name, con=config_center.mysql.engine, if_exists='append', index=False)

        logger.info(f"更新设备{group_ip}自动初始化静止数据到mysql")
        tb_name = "device_info_raw_data"
        table_exists = not config_center.mysql.query(f"show tables like '{tb_name}'").empty
        if table_exists:
            config_center.mysql.delete(f"DELETE FROM {tb_name} where group_ip = '{group_ip}'")
            logger.info(f"清除设备{group_ip}历史搜索到的静止标准差数据!")
        normal_data.to_sql(name=tb_name, con=config_center.mysql.engine, if_exists='append', index=False)

        return True
    else:
        return False


@celery_app.task(time_limit=2000)
def update_device_info(group_ip_lst, start_time=None, end_time=None):
    try:
        marke_label_dir = os.path.join(config_center.data_dir, "mark_label", current_date())
        calculate_device_info.main(group_ip_lst, start_time, end_time, marke_label_dir)
    except Exception as e:
        msg = f"九轴静止数据更新异常：{e}"
        logger.error(msg)
        raise Exception(msg)


# @celery_app.task(time_limit=2000)
# def update_device_info(group_ip, start_time=None, end_time=None):
#     device_info = calculate_device_info.get_device_info_by_sql(group_ip, start_time, end_time, config_center.influxdb)
#     if device_info.empty:
#         logger.warning(f"一体机{group_ip}静止标准差计算为空")
#     calculate_device_info.save_device_info_to_mysql(device_info, "yd_algo_device_info", config_center.mysql)


@celery_app.task(time_limit=2000)
def restart_edge(restart: bool = False, group_ip=None):
    if restart:
        logger.info(f"重启一体机{group_ip}")
        _sftp = sftp.SFTP(host=group_ip, username="root", password="root", port=22)
        _sftp.ssh_exec_command(cmd="/bin/bash /mnt/yidian/yd_algo/bin/deploy.sh", quiet=False)
        _sftp.ssh_exec_command(cmd="systemctl restart yd_algo.service", quiet=False)
        _sftp.ssh_exec_command(cmd="systemctl is-active yd_algo.service", quiet=False)
        _sftp.close()


@celery_app.task(time_limit=2000)
def restart_edge_server(group_ip_lst=None):
    if group_ip_lst is None:
        group_ip_lst = []

    group_ip_lst = library.get_online_groups() if len(group_ip_lst) == 0 else group_ip_lst
    for _group_ip in group_ip_lst:
        try:
            restart_edge(True, _group_ip)
        except Exception as e:
            logger.error(f"一体机{_group_ip}算法服务重启异常, 错误信息：{e}")


@celery_app.task(time_limit=2000)
def deploy_model(local_model_path, group_ip):
    _model_fn = os.path.basename(local_model_path)
    _remote_model_path = os.path.join("/mnt/userandup/yd_algo/model", _model_fn)

    logger.info(f"同步模型到一体机{group_ip}...")
    _sftp = sftp.SFTP(host=group_ip, username="root", password="root", port=22, timeout=5)
    _sftp.sftp_put("/mnt/userandup/yd_algo/model", [local_model_path], quiet=False)
    _sftp.ssh_exec_command("rm -rf /mnt/userandup/yd_algo/config/*")
    _sftp.sftp_put("/mnt/userandup/yd_algo/config/", ["data/config/deploy.yml"], quiet=False)
    logger.info(f"重启一体机{group_ip}算法服务")
    _sftp.ssh_exec_command(cmd="systemctl restart yd_algo.service", quiet=False)
    _sftp.close()


@celery_app.task(time_limit=2000)
def check_to_update(group_ip, start_time, end_time):
    raw_device_info = config_center.mysql.query(f"select * from yd_algo_device_info where group_ip = '{group_ip}'")
    if raw_device_info.empty:
        update_device_info(group_ip, start_time, end_time)
        return
    raw_device_info.loc[:, 'sensorNo'] = raw_device_info['sensorNo'].astype(int)
    raw_device_info.loc[:, 'CAN'] = raw_device_info['CAN'].astype(int)
    new_device_info = calculate_device_info.get_device_info_by_sql(group_ip, start_time, end_time)
    if new_device_info.empty:
        logger.info(f"一体机{group_ip}静止数据搜索为空, 跳过更新")
        return
    raw_device_ids = raw_device_info[config_center.device_ids].drop_duplicates()
    new_device_ids = new_device_info[config_center.device_ids].drop_duplicates()
    inner_device_ids = pd.merge(raw_device_ids, new_device_ids, on=config_center.device_ids, how="inner")

    raw_device_info_inner = pd.merge(raw_device_info, inner_device_ids, on=config_center.device_ids, how="inner")
    new_device_info_inner = pd.merge(new_device_info, inner_device_ids, on=config_center.device_ids, how="inner")
    std_cols = ["X1_std", "Y1_std", "Z1_std", "X2_std", "Y2_std", "Z2_std", "X3_std", "Y3_std", "Z3_std"]
    raw_arr = raw_device_info_inner[std_cols].values
    new_arr = new_device_info_inner[std_cols].values
    mat_sim = cosine_similarity_matrix(raw_arr, new_arr)
    inner_device_ids["update"] = (mat_sim <= 0.8)

    to_update_device_ids = inner_device_ids[inner_device_ids["update"]][config_center.device_ids]
    if to_update_device_ids.empty:
        logger.info(f"检测到静止标准差未发生明显变化，跳过本次更新")
        return

    to_update_device_info = pd.merge(new_device_info_inner, to_update_device_ids, on=config_center.device_ids,
                                     how="inner")
    calculate_device_info.save_device_info_to_mysql(to_update_device_info, "yd_algo_device_info")
    restart_edge(True, group_ip)


# @celery_app.task(time_limit=2000)
# def periodic_update():
#     end_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S CST")
#     start_time = add_time_to_timestamp(end_time, minutes=-5, format_str="%Y-%m-%d %H:%M:%S CST")
#     logger.info(f"start_time: {start_time}, end_time: {end_time}")
#
#     utc_end_time = any_datetime_to_utc(end_time, cst_time_format="%Y-%m-%d %H:%M:%S CST")
#     utc_start_time = any_datetime_to_utc(start_time, cst_time_format="%Y-%m-%d %H:%M:%S CST")
#     query_cmd = f"SELECT totalRain, speed FROM \"wind\" " \
#                 f"WHERE time < '{utc_end_time}' and time >= '{utc_start_time}'"
#     fengyu_data = config_center.influxdb.query(query_cmd)
#     if fengyu_data.empty:
#         logger.warning(f"风雨数据为空，跳过本次静止标准差的检测更新")
#         return
#
#     fengyu_data.loc[:, "speed"] = fengyu_data["speed"].astype(float)
#     fengyu_data.loc[:, "totalRain"] = fengyu_data["totalRain"].astype(float)
#     speed_mean = fengyu_data["speed"].mean()
#     rain_range = fengyu_data["totalRain"].max() - fengyu_data["totalRain"].min()
#     if speed_mean > 0 or rain_range > 0:
#         logger.info(f"当前风速均值或雨量增幅不为0，跳过本次静止标准差的检测更新")
#         return
#     logger.info(f"当前风速均值与雨量增幅均为0，准备检测静止数据标准差是否发生较大变化")
#
#     group_ip_lst = library.get_online_groups(config_center.mysql)
#     group_tasks = []
#     for _group_ip in group_ip_lst:
#         check_task = check_to_update.si(_group_ip, start_time, end_time)
#         group_tasks.append(check_task)
#
#     group_task = group(group_tasks)
#     logger.info(f"提交并行静止标准差检测更新任务: {group_task}")
#     group_task.apply_async()


@celery_app.task(time_limit=2000)
def model_deploy_callback(result):
    logger.info(f"TODO：模型发布后回调接口，待与后端对齐协议")


@celery_app.task(bind=True, time_limit=2000)
def self_learn(self, model_name, uid_list, label, save_train_data, start_train, _current_time):
    callback_data = {"trainId": self.request.id, "code": 200, "sensorModel": ""}
    try:
        uid_data = get_uid_data(uid_list)
        marked_label_data = get_marked_label_data_by_uid(uid_data)
        marked_label_data["CAN"] = marked_label_data["CAN"].astype(int)
        marked_label_data["sensorNo"] = marked_label_data["sensorNo"].astype(int)

        sql_cmd = f"select * from yd_algo_device_info"
        device_info = config_center.mysql.query(sql_cmd)
        device_info.drop(columns="init_time", inplace=True)
        device_info["CAN"] = device_info["CAN"].astype(int)
        device_info["sensorNo"] = device_info["sensorNo"].astype(int)

        _add_train = process_train_data(model_name, marked_label_data, label, device_info=device_info)
        _add_train["CAN"] = _add_train["CAN"].astype(int)
        _add_train["sensorNo"] = _add_train["sensorNo"].astype(int)

        logger.info(f"切换到算法专用数据库yd_algo")
        config_center.mysql.switch_db("yd_algo")
        _sql_cmd = f"select * from {model_name}"
        logger.info(f"获取当前模型{model_name}训练集: {_sql_cmd}")
        model_train_data = config_center.mysql.query(_sql_cmd)
        model_train_data["CAN"] = model_train_data["CAN"].astype(int)
        model_train_data["sensorNo"] = model_train_data["sensorNo"].astype(int)
        logger.info(f"切回初始数据库{config_center.mysql.initial_dbname}")
        config_center.mysql.switch_back()
        logger.info(f"在当前模型{model_name}基础上合并训练集")
        train_data = pd.concat([_add_train, model_train_data], ignore_index=True)

        trainer = Trainer(_data_dir=config_center.data_dir, _model_suffix=_current_time)
        if save_train_data:
            trainer.save_to_mysql(train_data)
        if start_train:
            logger.info(f"开始训练模型{trainer.model_name}")
            trainer.train(train_data=train_data)
            callback_data["sensorModel"] = trainer.model_name
            callback_data["msg"] = f"模型训练成功: {trainer.model_name}"
            logger.info(callback_data)
    except Exception as e:
        time.sleep(2)
        callback_data["msg"] = f"模型训练失败：{e}"
        callback_data["code"] = 300
        traceback.print_exc()

    config_center.request_class.train_callback(callback_data)

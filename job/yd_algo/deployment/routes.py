import copy
import io
import os
from pathlib import Path
import subprocess
import zipfile
from datetime import datetime
import xmlrpc.client

import requests
import yaml
from celery import chord, chain
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from flask import Flask, request, send_file
from celery.result import AsyncResult
from loguru import logger
from werkzeug.utils import secure_filename

from yd_algo.deployment.db_dash import decrypt_file
from yd_algo.utils import time
from yd_algo.deployment import config_center
from yd_algo.deployment import library
from yd_algo.deployment import tasks

app = Flask(__name__)


@app.route('/')
@app.route('/index')
def index():
    """
    Test Get, Hello world.
    :return:
    """

    return "Hello, World!"


def modify_config(_config_dir="data/config", **kwargs):
    _config_path = os.path.join(_config_dir, "deploy.yml")
    _server_config_path = _config_path

    yaml1 = YAML()
    with open(_server_config_path) as f:
        server_config = yaml1.load(f)

    env_name = server_config["env"]

    for key in kwargs:
        server_config[env_name][key] = kwargs[key]

    yaml2 = YAML()
    yaml2.preserve_quotes = True  # 保留引号标记
    yaml2.indent(mapping=2, sequence=4, offset=2)  # 标准缩进
    # 创建保留顺序的字典结构
    preserved_data = CommentedMap()
    for key, value in server_config.items():
        preserved_data[key] = value

    Path(_config_dir).mkdir(parents=True, exist_ok=True)
    # 写入文件
    with open(_config_path, 'w') as f:
        yaml2.dump(preserved_data, f)

    return _server_config_path


@app.route('/yd_algo/update_config', methods=["post"])
def update_config():
    content_type = request.headers.get("Content-Type")

    code = 200
    msg = ""
    if content_type == "application/x-yaml":
        try:
            base_config = yaml.safe_load(request.data)
            _server_config_path = modify_config(**base_config)
            library.deploy_config(_server_config_path)

            msg += "算法服务配置已修改\n"

            if base_config.get("redis"):
                result = subprocess.run(["/usr/local/bin/supervisorctl restart celery celery_default yd_algo"],
                                        shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if result.returncode == 0:
                    msg += f"算法依赖服务celery、gunicorn已更新: std_err: {result.stderr.decode()}, std_out: {result.stdout.decode()}\n"
                else:
                    code = 300
                    msg += f"算法依赖服务celery、gunicorn更新失败: std_err: {result.stderr.decode()}, std_out: {result.stdout.decode()}\n"
        except BaseException as e:
            return {"code": 300, "msg": f"""配置更新失败，错误信息：{e}"""}
    else:
        return {"code": 300, "msg": f"Content-Type of {content_type} not supported, retry with application/x-yaml!"}

    return {"code": code, "msg": msg}


@app.route('/yd_algo/update_device_info', methods=["POST"])
def update_device_info():
    code = 200
    try:
        logger.info(f"update_device_info参数：{request.json}")
        start_time = request.json.get("start_time", None)
        end_time = request.json.get("end_time", None)
        edge_arg = request.json.get("edge", "false").lower()
        group_ip_arg = request.json.get("group_ip", [])
        if isinstance(group_ip_arg, str):
            group_ip_lst = [group_ip_arg]
        elif isinstance(group_ip_arg, list):
            group_ip_lst = group_ip_arg
        else:
            return {"code": 300, "msg": f"{group_ip_arg}类型出错, 仅支持字符串(单个一体机ip)或列表(或多个一体机)"}

        if edge_arg not in {"true", "false"}:
            return {"code": 300, "msg": f"edge参数只能取值为false或true, 不支持: {edge_arg}"}
        edge = True if edge_arg == "true" else False

        task_id = f"update_{time.current_time()}"
        update_device_info_task = tasks.update_device_info.s(group_ip_lst, start_time, end_time)
        if not edge:
            callback_task = tasks.restart_yd_algo.si()
        else:
            callback_task = tasks.restart_edge_server.si(group_ip_lst)

        # 构建任务链
        task_chain = chain(update_device_info_task, callback_task)
        job_result = task_chain.apply_async(task_id=task_id)
    except BaseException as e:
        return {"code": 300, "msg": f"""九轴静止数据标准差更新任务提交失败：{e}"""}

    return {"code": code, "msg": f"九轴静止数据标准差更新任务已提交: {job_result.status}", "task_id": job_result.id}


@app.route('/yd_algo/export_data', methods=["post"])
def export_data():
    try:
        query_list = request.json
        logger.info(f"export_data接口接收到参数：{query_list}")
        modify_config(**{"export_data": [
            f'{_query["start_time"]},{_query["end_time"]},'
            f'{_query.get("group_ip", "")},{_query.get("can_no", "")},'
            f'{_query.get("sensor_no", "")},{_query["label"]}'
            for _query in query_list]})

        task_id = f"export_{time.current_time()}"
        result = tasks.export_data_task.apply_async(args=(task_id,), task_id=task_id)
    except BaseException as e:
        return {"code": 300, "msg": f"导出数据任务提交失败：{e}", "task_id": ""}

    return {"code": 200, "msg": f"已提交打标数据导出任务，请耐心等待: {result.status}",
            "task_id": result.id}


@app.route('/yd_algo/download_data', methods=["get"])
def download_data():
    try:
        # 动态生成文件内容
        today = datetime.today().strftime("%Y-%m-%d")
        download_dir = f"data/mark_label/{today}"
        file_list = [os.path.join(download_dir, _fn) for _fn in os.listdir(download_dir) if _fn.endswith(".csv")]

        memory_file = io.BytesIO()
        with zipfile.ZipFile(memory_file, "w", zipfile.ZIP_DEFLATED) as zf:
            for _file in file_list:
                with open(_file, 'rb') as fp:
                    _file_basename = os.path.basename(_file)
                    zf.writestr(os.path.join(today, _file_basename), fp.read())
        memory_file.seek(0)
    except BaseException as e:
        return {"code": 300, "msg": f"打标数据下载失败，错误信息：{e}"}

    return send_file(memory_file, as_attachment=True, download_name=f"{today}.zip")


@app.route('/yd_algo/upload_data', methods=['POST'])
def upload():
    try:
        params = request.form.to_dict()
        delete_exist_data_arg = params.get("delete_exist_data", 'false').lower()
        start_train_arg = params.get("start_train", "false").lower()
        # 参数校验
        if start_train_arg not in {"false", "true"}:
            return {"code": 300, "msg": f"start_train参数传入错误: {start_train_arg}, 可选取值：['false', 'true']"}

        if delete_exist_data_arg not in ['true', 'false']:
            return {"code": 300, "msg": "delete_exist_data只能取值为true或者false"}

        start_train = True if start_train_arg == 'true' else False
        delete_exist_data = True if delete_exist_data_arg == 'true' else False

        # 检查是否有文件在请求中
        if 'zipfile' not in request.files:
            return {"code": 300, "msg": f"request.files：{request.files}, request.form: {request.form.to_dict()}"}
        file = request.files['zipfile']
        # 如果用户没有选择文件，浏览器可能会提交一个没有文件名的空部分
        if file.filename == '' or not file:
            return {"code": 300, "msg": f"压缩包不含文件内容"}

        decompress_task_id = time.current_time()
        receive_data_task = tasks.receive_and_decompress.s(decompress_task_id, file.filename,
                                                           file.read(), delete_exist_data)
        if start_train:
            train_task_id = f"basic_train_{decompress_task_id}"
            task_chain = chain(receive_data_task | tasks.train_task.s())
            logger.info(f"创建训练任务task_id: {train_task_id}")
            job_result = task_chain.apply_async(task_id=train_task_id)
            return {"code": 200,
                    "msg": f"模型训练任务已提交（timeout为20分钟），请耐心等待：{job_result.status}",
                    "task_id": job_result.id}
        else:
            # TODO: 实现仅提交上传数据任务
            pass

    except BaseException as e:
        return {"code": 300, "msg": f"打标数据上传失败：{e}"}

    return {"code": 200, "msg": f"打标数据已成功上传!"}


@app.route('/yd_algo/upload_model', methods=['POST'])
def upload_model():
    try:
        params = request.form.to_dict()
        logger.info(f"upload_model接口接收到参数：{params}")
        decrypt = params.get("decrypt", 'true').lower()
        # 参数校验
        if decrypt not in {"false", "true"}:
            return {"code": 300, "msg": f"decrypt参数传入错误: {decrypt}, 可选取值：['false', 'true']"}

        if 'file' not in request.files:
            return {"code": 300, "msg": "没有选择文件"}

        file = request.files['file']

        # 检查用户是否选择了文件
        if file.filename == '':
            return {"code": 300, "msg": "没有选择文件"}

        file_name = secure_filename(file.filename)
        if decrypt == 'true':
            model_file_content, file_name = decrypt_file(file.read(), config_center.encode_key)
            model_path = os.path.join(config_center.config_parser.model_dir, file_name)
            logger.info(f"写入模型到路径：{model_path}")
            with open(model_path, 'wb') as f:
                f.write(model_file_content)
        else:
            # 保存文件
            file.save(os.path.join(config_center.config_parser.model_dir,  file_name))

        model_name = file_name.rstrip(".pkl")
    except BaseException as e:
        return {"code": 300, "msg": f"模型文件上传失败：{e}"}

    return {"code": 200, "msg": f"模型文件已成功上传!", "model_name":  model_name}


@app.route('/yd_algo/train', methods=['POST'])
def train():
    try:
        task_id = "train_default_id" if request.json.get("task_id") is None else request.json.get("task_id")

        logger.info(f"创建训练任务task_id: {task_id}")
        job_result = tasks.train_task.apply_async(args=(task_id,), task_id=task_id)

    except BaseException as e:
        return {"code": 300, "msg": f"模型训练任务提交失败：{e}", "task_id": ""}

    return {"code": 200, "msg": f"模型训练任务已提交（timeout为20分钟），请耐心等待: {job_result.status}",
            "task_id": job_result.id}


@app.route('/yd_algo/query_models', methods=['POST'])
def query_models():
    model_names = os.listdir("data/model")

    return {"model_names": [{"sensor_model": model_name.rstrip(".pkl")} for model_name in model_names]}


@app.route('/yd_algo/query_internal_strategy_list', methods=['POST'])
def query_internal_strategy_list():
    try:
        config_center.init(_data_dir="data", mode="deploy", logger_prefix="deploy")
        return {"code": 200, "msg": "", "internal_strategy_list": config_center.strategy_config.internal_strategy_names}
    except Exception as e:
        return {"code": 300, "msg": f"查询内置策略列表失败：{e}", "internal_strategy_list": []}


@app.route('/yd_algo/query_strategy_config', methods=['POST'])
def query_strategy_config():
    """查询已发布策略列表"""
    try:
        config_center.init(_data_dir="data", mode="deploy", logger_prefix="deploy")
        return {"code": 200, "msg": "", "strategy_config": config_center.strategy_config.deploy_strategy_config.to_dict()}

    except Exception as e:
        return {"code": 300, "msg": f"查询已发布策略列表失败：{e}", "strategy": {}}


@app.route('/yd_algo/down_strategy', methods=['POST'])
def down_strategy():
    try:
        config_center.init(_data_dir="data", mode="deploy", logger_prefix="deploy")
        strategy_name = request.json.get("strategy_name")

        deploy_strategy_config = config_center.strategy_config.deploy_strategy_config.to_dict()
        del deploy_strategy_config[strategy_name]
        modify_config(**{"strategy_names": deploy_strategy_config})
    except Exception as e:
        return {"code": 300, "msg": f"下线策略失败：{e}"}

    return {"code": 200, "msg": f"已下线策略：{strategy_name}"}


@app.route('/yd_algo/update_server', methods=['POST'])
def update_model():
    try:
        config_center.init(_data_dir="data", mode="deploy", logger_prefix="deploy")
        _strategy_name = request.json.get("strategy_name", None)
        _default_strategy_config = None
        _strategy_value = None
        if _strategy_name is None:
            _strategy_name = "default_strategy"
            _default_strategy_config = request.json.get("default_strategy", None)
            if _default_strategy_config is not None:
                # 兼容旧版本
                current_default_strategy_value = config_center.strategy_config.deploy_strategy_config.get(
                    "default_strategy").to_dict()
                current_default_strategy_value["sensor_model"] = _default_strategy_config["sensor_model"]
                _strategy_value = current_default_strategy_value
            else:
                return {"code": 300, "msg": "未传入模型参数，不会进行任何操作！"}
        else:
            _strategy_value = request.json.get("strategy_value")
            if _strategy_value.get("internal_strategy_name") is None or _strategy_value.get("sensor_model") is None:
                return {"code": 300, "msg": "未传入内置策略或模型参数，不会进行任何操作！"}

        if _strategy_name != "default_strategy" and _strategy_value.get("device") is None:
            return {"code": 300, "msg": "非默认策略未传入设备参数（必传），不会进行任何操作！"}
        if _strategy_name != "default_strategy":
            modify_device_config = copy.deepcopy(_strategy_value.get("device"))
            for device_ip in _strategy_value.get("device"):
                for can in _strategy_value.get("device").get(device_ip).keys():
                    # json传入的can为str，需要转换成int
                    if isinstance(can, str):
                        modify_device_config[device_ip][int(can)] = modify_device_config[device_ip][can]
                        del modify_device_config[device_ip][can]
            _strategy_value["device"] = modify_device_config

        deploy_to_edge = request.json.get("deploy_to_edge", "false").lower()
        if deploy_to_edge not in {"true", "false"}:
            return {"code": 300, "msg": "deploy_to_edge参数只能取值为true或者false"}
        deploy_to_edge = True if deploy_to_edge == "true" else False
        group_ip_lst = [request.json.get("group_ip")] if isinstance(request.json.get("group_ip", []), str) else \
            request.json.get("group_ip", [])

        _model_name = _strategy_value.get("sensor_model")
        _model_path = os.path.join("data/model/", f"{_model_name}.pkl")
        _model_exists = os.path.exists(_model_path)
        if not _model_exists:
            return {"code": 300, "msg": f"模型不存在：{_model_name}"}

        _deploy_strategy_config = config_center.strategy_config.deploy_strategy_config.to_dict()
        _deploy_strategy_config[_strategy_name] = _strategy_value
        _server_config_path = modify_config(**{"strategy_names": _deploy_strategy_config})

        if not deploy_to_edge:
            operate_rsp = requests.post("http://localhost:5000/yd_algo/operate",
                                        json={"operation": "status"},
                                        headers={'Content-Type': 'application/json'})
            if operate_rsp.json().get("msg") != 'running':
                return {"code": 200, "msg": f"服务器模型配置已更新为{_model_name}，但算法服务未处于运行状态，不会重启服务器算法服务！"}
            logger.info(f"热更算法服务所使用的模型为{_model_name}")
            job_result = tasks.restart_yd_algo.apply_async()
            return {"code": 200, "msg": f"服务器模型配置已更新为{_model_name}, "
                                        f"算法服务热更任务已提交, task_id: {job_result.id}, "
                                        f"task_status: {job_result.status}"}

        group_ip_lst = library.get_online_groups() if group_ip_lst == [] else group_ip_lst
        group_tasks = []
        for _group_ip in group_ip_lst:
            task_signature = tasks.deploy_model.si(_model_path, _group_ip)
            group_tasks.append(task_signature)
        chord_task = chord(group_tasks, tasks.model_deploy_callback.s())

        # 执行任务链
        job_result = chord_task.apply_async()
    except BaseException as e:
        return {"code": 300, "msg": f"服务更新任务提交失败：{e}"}

    return {"code": 200, "msg": f"一体机{group_ip_lst}算法模型{_model_name}发布任务已提交",
            "task_status": job_result.status, "task_id": job_result.id}


@app.route('/yd_algo/query_task_status', methods=['POST'])
def query_task_status():
    try:
        job_id = request.json["task_id"]

        result = AsyncResult(job_id, app=tasks.celery_app)
        if result is None:
            return {"code": 300, "msg": f"任务task_id不存在: {job_id}, 请重新创建任务后重试"}
    except BaseException as e:
        return {"code": 300, "msg": f"任务查询失败：{e}"}

    return {"code": 200, "msg": f"任务查询正常", "task_status": result.status}


@app.route('/yd_algo/deploy_code', methods=["POST"])
def deploy_code():
    try:
        group_ip_arg = request.json.get("group_ip")
        if isinstance(request.json.get("group_ip"), str):
            group_ip_lst = [request.json.get("group_ip")]
        elif isinstance(request.json.get("group_ip"), list):
            group_ip_lst = request.json.get("group_ip")
        elif request.json.get("group_ip") is None:
            group_ip_lst = []
        else:
            return {"code": 300, "msg": f"不支持的group_ip参数类型：{group_ip_arg}"}

        task_id = f"deploy_{time.current_time()}"
        project_dir_name = os.path.basename(config_center.project_dir)

        group_ip_lst = library.get_online_groups() if group_ip_lst == [] else group_ip_lst
        group_tasks = []
        for _group_ip in group_ip_lst:
            task_signature = tasks.deploy_code_to_edge.si(project_dir_name, _group_ip)
            group_tasks.append(task_signature)
        chord_task = chord(group_tasks, tasks.deploy_callback.s())
        task_chain = chain(tasks.package_project.s(), chord_task)

        # 执行任务链
        job_result = task_chain.apply_async(task_id=task_id)
    except BaseException as e:
        return {"code": 300, "msg": f"代码发布任务提交失败: {e}"}

    return {"code": 200, "msg": f"代码发布任务已提交", "task_status": job_result.status, "task_id": task_id}


@app.route('/yd_algo/operate', methods=["POST"])
def algo_operate():
    try:
        group_ip_lst = request.json.get("group_ip", [])
        operation = request.json.get("operation", "status")
        edge = request.json.get("edge", "false")

        logger.info(f"接收到算法服务操作接口参数：{request.json}")
        optional_operations = {"is-active", "restart", "stop"}
        if edge.lower() == "true" and operation not in optional_operations:
            return {"code": 300, "msg": f"Optional operations are: {optional_operations}"}

        if edge.lower() == "true":
            edge_status = {}
            group_ip_lst = library.get_online_groups() if group_ip_lst == [] else group_ip_lst
            for group_ip in group_ip_lst:
                if operation != "is-active":
                    library.operate_edge_algo_server(group_ip, operation, timeout=5)
                edge_status[group_ip] = library.operate_edge_algo_server(group_ip, action="is-active", timeout=5)
            return {"code": 200, "msg": edge_status}

        groups = {"groups": group_ip_lst}
        optional_operations = {"restart", "stop", "status"}
        if operation not in optional_operations:
            return {"code": 300, "msg": f"Optional operations are: {optional_operations}"}

        if operation == "status":
            status = library.get_yd_algo_status()
            if "RUNNING" in {status["dispatch"], status["dispatch_bak"]} and\
                    status["nginx"] == "RUNNING" and "RUNNING" in {status["yd_algo1"], status["yd_algo2"]}:
                logger.info(f"yd_algo与yd_algo_bak服务有一个服务在运行，返回running状态")
                return {"code": 200, "msg": "running"}
            else:
                return {"code": 300, "msg": status}

        if operation == "stop":
            logger.info(f"同时停止yd_algo与yd_algo_bak服务")
            result = library.supervisor_operate("stop", "dispatch")
            if result:
                return {"code": 200, "msg": "stopped"}
            else:
                return {"code": 300, "msg": "dispatch服务停止异常，请检查dispatch服务运行状态！"}

        if operation == "restart":
            logger.info(f"修改groups参数")
            modify_config(**groups)
            job_result = tasks.restart_yd_algo.apply_async()
            return {"code": 200, "msg": f"算法服务热更任务已提交, task_id: {job_result.id}, task_status: {job_result.status}"}

    except Exception as e:
        return {"code": 300, "msg": f"{e}"}

    return {"code": 300, "msg": "error"}


@app.route('/yd_algo/self_learning', methods=["POST"])
def self_learning():
    try:
        logger.info(f"接收到人工打标接口参数：{request.json}")
        model_name = request.json.get("model_name")
        uid_list = request.json.get("uid_list")
        label = request.json.get("label")
        task_id = request.json.get("task_id")
        save_train_data_arg = request.json.get("save_train_data", "false").lower()
        start_train_arg = request.json.get("start_train", "false").lower()
        if save_train_data_arg not in {"false", "true"}:
            return {"code": 300, "msg": f"save_train_data参数输入错误: {save_train_data_arg}, 必须为false或true"}

        if start_train_arg not in {"false", "true"}:
            return {"code": 300, "msg": f"start_train_arg参数输入错误: {start_train_arg}, 必须为false或true"}

        if not isinstance(label, int):
            _log_msg = f"label参数输入错误: {label}, 必须为int类型"
            logger.error(_log_msg)
            raise Exception(_log_msg)

        save_train_data = True if save_train_data_arg == "true" else False
        start_train = True if start_train_arg == "true" else False
        _model_suffix = time.current_time()
        task_id = f"mark_train_{_model_suffix}" if task_id is None else task_id

        job_result = tasks.self_learn.apply_async(args=(model_name, uid_list, label,
                                                        save_train_data, start_train, _model_suffix), task_id=task_id)
    except Exception as e:
        return {"code": 300, "msg": f"人工打标任务提交异常：{e}"}

    return {"code": 200, "msg": f"人工打标任务提交成功", "task_id": job_result.id, "task_status": job_result.status}


@app.route('/yd_algo/supervisor', methods=["POST"])
def supervisor():
    try:
        operation = request.json.get("operation")
        process_name = request.json.get("process_name")
        url = "http://localhost:9001/RPC2"
        server = xmlrpc.client.ServerProxy(url)
        if operation == "status":
            process_info = server.supervisor.getProcessInfo(process_name)
            return {"code": 200, "msg": process_info["statename"]}

        if operation == "start":
            result = server.supervisor.startProcess(process_name)
            return {"code": 200, "msg": "", "result": result}

        if operation == "stop":
            result = server.supervisor.stopProcess(process_name)
            return {"code": 200, "msg": "", "result": result}

    except Exception as e:
        return {"code": 300, "msg": f"xrpc接口调用异常: {e}"}

    return {"code": 300, "msg": f"unsupported operation {operation}"}


@app.route('/yd_algo/execute', methods=["POST"])
def execute():
    try:
        command = request.json.get("cmd")
        if not isinstance(command, list):
            return {"code": 300, "msg": f"cmd参数必须为列表类型，当前传入的取值为: {command}"}

        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode == 0:
            return {"code": 200, "msg": result.stdout}

    except Exception as e:
        return {"code": 300, "msg": f"命令执行异常: {e}"}

    return {"code": 300, "msg": f"命令执行异常: {result.stderr}"}


@app.route('/yd_algo/auto_init_std', methods=["POST"])
def init_std():
    try:
        group_ip_arg = request.json.get("group_ip", [])
        search_time = float(request.json.get("search_time", 30))
        min_time = float(request.json.get("min_time", 20))
        window_size = request.json.get("window_size", "3min")
        min_samples = request.json.get("min_samples", 360)
        edge_arg = request.json.get("edge", "false").lower()
        logger.info(f"接收到自动初始化标准差接口参数：{request.json}")
        if isinstance(group_ip_arg, str):
            group_ip_set = {group_ip_arg}
        elif isinstance(group_ip_arg, list):
            group_ip_set = set(group_ip_arg)
        else:
            return {"code": 300, "msg": f"{group_ip_arg}类型出错, 仅支持字符串(单个一体机ip)或列表(或多个一体机)"}

        if edge_arg not in {"true", "false"}:
            return {"code": 300, "msg": f"edge参数只能取值为false或true, 不支持: {edge_arg}"}
        edge = True if edge_arg == "true" else False

        group_ip_set = library.get_online_groups() if len(group_ip_set) == 0 else group_ip_set
        job_status = {}
        for _group_ip in group_ip_set:
            # 生成任务ID
            chain_task_id = f"update_{_group_ip}_sensor_std"

            init_task_id = f"{chain_task_id}_init"
            restart_task_id = f"{chain_task_id}_restart"
            time_id = time.current_time()
            if edge:
                chain_task_id = f"{chain_task_id}_edge"
                init_task_id = f"{init_task_id}_edge"
                restart_task_id = f"{restart_task_id}_edge"
            chain_task_id = f"{chain_task_id}_{time_id}"
            init_task_id = f"{init_task_id}_{time_id}"
            restart_task_id = f"{restart_task_id}_{time_id}"

            if edge:
                job_result = chain(
                    tasks.init_edge.si(_group_ip, search_time, min_time, window_size, min_samples).set(task_id=init_task_id),
                    tasks.restart_edge.si(_group_ip).set(task_id=restart_task_id)
                ).apply_async(task_id=chain_task_id)
            else:
                job_result = chain(
                    tasks.init_edge.si(_group_ip, search_time, min_time, window_size, min_samples).set(task_id=init_task_id),
                    tasks.restart_yd_algo.s().set(task_id=restart_task_id)
                ).apply_async(task_id=chain_task_id)

            job_status[_group_ip] = job_result.status
            logger.info(f"自动初始化{_group_ip}九轴静止标准差任务已提交，任务状态为：{job_result.status}")

    except BaseException as e:
        return {"code": 300, "msg": f"自动更新九轴数据初始化任务提交失败: {e}"}

    return {"code": 200, "msg": f"自动更新九轴数据初始化任务已提交", "task_status": job_status}


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Sensor Deploy Server',
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-d', dest='data_dir', help="yaml format file path: default use deploy.yml under project dir")
    parser.add_argument('--debug', dest='debug', action='store_true', help="open debug mode")
    parser.add_argument('-p', dest='port', type=int, default=5000, help="flask port")
    opts = parser.parse_args()

    config_center.init(_data_dir=opts.data_dir, mode="deploy", logger_prefix="deploy")
    # _config = DataBaseConfig(config_center.config_parser)
    # config_center.redis_client = database.Redis(_config)
    app.run(port=opts.port, debug=opts.debug, host="0.0.0.0", use_reloader=True)

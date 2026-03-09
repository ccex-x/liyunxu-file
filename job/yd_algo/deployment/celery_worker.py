import time

from loguru import logger

from yd_algo.deployment import config_center
from yd_algo.deployment import tasks


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Sensor Detection Server')
    parser.add_argument('-d', dest='data_dir', help="yaml format file path: default use deploy.yml under project dir")
    parser.add_argument('--queue', dest="queue_name", type=str, default='default')
    parser.add_argument('--beat', dest="start_beat", action='store_true', help="Start Celery Beat")
    parser.add_argument('--flower', dest="start_flower", action='store_true', help="Start Flower Web UI")
    parser.add_argument('--flower_port', dest="flower_port", type=str, default='5555',
                        help="Flower port (default: 5555)")
    opts = parser.parse_args()

    worker_name = opts.queue_name

    while True:
        try:
            if config_center.init_success:
                config_center.init(mode="deploy", _data_dir=opts.data_dir, logger_prefix="celery")

            concurrency = 1
            if "pool" in opts.queue_name:
                celery_config = config_center.config_parser.celery_config
                if celery_config is None:
                    concurrency = 5
                else:
                    concurrency = celery_config.get(opts.queue_name).get("concurrency")

            if opts.start_flower:
                # 启动Flower监控
                argv = [
                    'flower',
                    f'--port={opts.flower_port}',
                    '--loglevel=info'
                ]
            elif not opts.start_beat:
                argv = [
                    'worker',
                    '-E',
                    f'--concurrency={concurrency}',
                    f'--queues={opts.queue_name}',
                    f'--hostname={opts.queue_name}',
                    '--loglevel=info'
                ]
            else:
                argv = [
                    'beat',
                    '--loglevel=info'
                ]

            logger.info(f"启动celery worker {opts.queue_name}")
            tasks.celery_app.start(argv=argv)
        except BaseException as e:
            logger.error(f"celery worker {opts.queue_name}执行异常：{e}, 5秒后尝试重新启动...")
            time.sleep(5)

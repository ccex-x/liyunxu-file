import argparse
import importlib
import os
import pathlib
import pickle

from loguru import logger
import pandas as pd
from sklearn.model_selection import train_test_split

from yd_algo.config.train_config import TrainConfig
from yd_algo.data_process.feature_process import BaseProcessor
from yd_algo.deployment import config_center
from yd_algo.model import algorithm
from yd_algo.model.base_model import BaseModel
from yd_algo.utils import evaluation
from yd_algo.utils.decorator import metric_time
from yd_algo.utils.time import current_time


class Trainer:
    def __init__(self, _data_dir, _model_suffix=None):
        self.train_config = TrainConfig(_data_dir)
        if _model_suffix is None:
            _model_suffix = current_time()

        self._model_name = f"{self.train_config.train_encode}_{_model_suffix}"

        self.model: BaseModel = getattr(algorithm, self.train_config.algorithm_class)(self.train_config.parameters)

        data_processor_module = importlib.import_module(self.train_config.data_processor_module)

        self.data_processor: BaseProcessor = getattr(
            data_processor_module, self.train_config.data_processor_class_name
        )(_data_dir=_data_dir, data_processor_func_name=self.train_config.data_processor_func_name,
          min_periods=self.train_config.min_periods, use_features=self.use_features,
          window_size=self.train_config.window_size)

        self.processor_func = self.data_processor.processor_func

    @property
    def model_dir(self):
        return self.train_config.model_dir

    @property
    def model_name(self):
        return self._model_name

    @property
    def label_name(self):
        return self.train_config.label_name

    @property
    def use_features(self) -> dict:
        return self.train_config.use_features

    @property
    def feature_names(self):
        _feature_names = []
        for axis_col, _use_feature_names in self.use_features.items():
            for _feature_name in _use_feature_names:
                _feature_names.append(f"{axis_col}_{_feature_name}")
        return _feature_names

    @property
    def train_data_dir(self):
        return self.train_config.train_data_dir

    def remark_label(self, model_name, load=False):
        _train_data = self.data_processor.get_train_data(load=load)
        logger.info(f"加载模型: {model_name}")
        classifier = self.load(self.train_config.model_dir, model_name)
        preds = classifier.predict(_train_data)
        _train_data["predictions"] = preds
        logger.info(f"过滤掉非静止类别中模型预测为静止类别的数据")
        _remark_train = _train_data.query("label != 0 and predictions != 0").reset_index(drop=True)
        _remark_train.drop(columns='predictions', inplace=True)

        return _remark_train

    @metric_time
    def train(self, **kwargs) -> pd.DataFrame:
        if kwargs.get("train_data") is None:
            train_data = self.data_processor.get_train_data(**kwargs)
        else:
            train_data = kwargs.get("train_data")

        if train_data.empty:
            raise Exception("训练数据为空！请检查静止标准差数据与传感器数据交集是否不为空！")

        features, labels = train_data.drop(columns=self.label_name), train_data[self.label_name]
        features = features[self.feature_names]
        # x_train, x_test, y_train, y_test = train_test_split(features, labels, test_size=0.2, random_state=42)

        self.model.fit(features, labels, _processor_func=self.processor_func)
        self.save(self.model, self.train_config.model_dir, self.model_name)

        train_preds = self.model.predict(features)
        preds = self.model.predict(features, proba=True)

        report = evaluation.get_classification_report(labels, train_preds,
                                                      class_names=self.model.classes, col_multi_indexes=["train"])
        logger.info(f"评估指标如下：\n{report}")
        train_data["prediction"] = preds
        return train_data

    @metric_time
    def evaluate(self, model_name, load=False):
        _train_data = self.data_processor.get_train_data(load=load)
        features, labels = _train_data.drop(columns=self.label_name), _train_data[self.label_name]

        classifier = self.load(self.train_config.model_dir, model_name)
        preds = classifier.predict(features)
        report = evaluation.get_classification_report(preds, labels, class_names=classifier.classes)
        logger.info(f"评估指标如下：\n{report}")

        _train_data["prediction"] = preds
        return _train_data

    @metric_time
    def predict(self, model_name, load=False, raw_data=None, device_info=None):
        if raw_data is None:
            _train_data = self.data_processor.get_train_data(load=load)
            features = _train_data.drop(columns=self.label_name)
        else:
            features = self.processor_func(df={"sensor": raw_data.drop(columns="time")},
                                           device_info=device_info, mode="train")

            if features.empty:
                raise Exception("打标数据经处理后为空！")

        classifier = self.load(self.train_config.model_dir, model_name)
        preds = classifier.predict(features)
        features["predictions"] = preds
        if raw_data is None:
            predict_path = pathlib.Path(self.train_data_dir) / "predict.csv"
            features.to_csv(predict_path, header=True, index=False, encoding='utf-8')

        return features

    def save(self, model: BaseModel, file_dir, file_name):
        pathlib.Path(file_dir).mkdir(parents=True, exist_ok=True)

        _file_path = os.path.join(file_dir, f"{file_name}.pkl")
        with open(_file_path, 'wb') as f:
            pickle.dump(model, f)

        logger.info(f"模型已保存到：{_file_path}")

    def save_to_mysql(self, train_data):
        yd_algo_db = "yd_algo"
        logger.info(f"切换到算法专用数据库{yd_algo_db}")
        config_center.mysql.switch_db(yd_algo_db)
        logger.info(f"保存模型{self.model_name}训练集到表格{self.model_name}")
        train_data.to_sql(self.model_name, con=config_center.mysql.engine, if_exists="replace", index=False)
        logger.info(f"切回初始数据库{config_center.mysql.initial_dbname}")
        config_center.mysql.switch_back()

    def load(self, file_dir, file_name):
        _file_path = os.path.join(file_dir, f"{file_name}.pkl")
        with open(_file_path, 'rb') as f:
            return pickle.load(f)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Sensor Algorithm Training',
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-d', dest='data_dir')
    parser.add_argument('--load', dest='load', action='store_true',
                        help="load train data from local")
    parser.add_argument('--mode', dest='mode', choices=['train', 'predict', 'remark', 'evaluate'], default='train',
                        help="Mode to run the program (train, predict, remark, evaluate). Default is 'train'.")
    parser.add_argument('--model_name', dest='model_name', help="model name for remark-mode")
    opts = parser.parse_args()

    config_center.init(mode="train", _data_dir=opts.data_dir, logger_prefix="train")

    trainer = Trainer(config_center.data_dir)
    if opts.mode == "train":
        train_data = trainer.train(load=opts.load)
        trainer.data_processor.save_predictions(train_data)
    elif opts.mode == "remark":
        # model_name = "m8_2025_05_19_14_41_49" base_model
        # model_name = "m8_2025_05_19_16_32_24" 0,10,11 xili multi-class model
        remark_train = trainer.remark_label(model_name=opts.model_name, load=opts.load)
        trainer.data_processor.save_predictions(remark_train)
    elif opts.mode == "evaluate":
        # model_name = "m8_2025_05_19_16_32_24"
        eval_data = trainer.evaluate(model_name=opts.model_name, load=opts.load)
        trainer.data_processor.save_predictions(eval_data)

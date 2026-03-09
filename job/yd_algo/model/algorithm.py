import numpy as np
from sklearn.svm import SVC
from sklearn.svm import OneClassSVM

from yd_algo.model.base_model import BaseModel
from yd_algo.utils.decorator import metric_time


class SVClassifier(BaseModel):
    def __init__(self, parameters=None):
        super().__init__(parameters)

        self._model = None
        self._feature_names = None
        self._processor_func = None

    @property
    def feature_names(self) -> list:
        return self._feature_names

    @property
    def classes(self):
        return self._model.classes_

    def process(self, data):
        device_info = data["device_info"]
        return self._processor_func(data, device_info=device_info)

    def fit(self, features, labels=None, **kwargs):
        if kwargs.get("_processor_func"):
            self._processor_func = kwargs.get("_processor_func")
        self._model: SVC = SVC(**self.parameters)
        self._model.fit(features, labels)
        if hasattr(features, "columns") and self._feature_names is None:
            self._feature_names = features.columns.tolist()

        return self

    @metric_time
    def predict(self, features, proba=False) -> np.array:
        # jingzhi proba: self._model.predict_proba(features)[:, 0]
        if self.feature_names is not None:
            return self._model.predict(features[self.feature_names])
        else:
            return self._model.predict(features)


class OneClassSVMClassifier(BaseModel):
    def __init__(self, parameters=None):
        super().__init__(parameters)

        self._model = None
        self._feature_names = None
        self._processor_func = None

    @property
    def feature_names(self) -> list:
        return self._feature_names

    @property
    def classes(self):
        return

    def process(self, data):
        device_info = data["device_info"]
        return self._processor_func(data, device_info=device_info)

    def fit(self, features, labels=None, **kwargs):
        if kwargs.get("_processor_func"):
            self._processor_func = kwargs.get("_processor_func")
        self._model: OneClassSVM = OneClassSVM(**self.parameters)
        self._model.fit(features, labels)
        if hasattr(features, "columns") and self._feature_names is None:
            self._feature_names = features.columns.tolist()

        return self

    @metric_time
    def predict(self, features, proba=False) -> np.array:
        if self.feature_names is not None:
            return self._model.predict(features[self.feature_names])
        else:
            return self._model.predict(features)

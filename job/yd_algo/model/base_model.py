from abc import abstractmethod, ABC

import numpy as np
import pandas as pd


class BaseModel(ABC):
    def __init__(self, parameters: dict = None):
        self.parameters = parameters

    @property
    @abstractmethod
    def feature_names(self) -> list:
        # A str list of feature names.
        pass

    @abstractmethod
    def fit(self, features: pd.DataFrame, labels: pd.Series = None, **kwargs):
        pass

    @abstractmethod
    def predict(self, features: pd.DataFrame, proba: bool = False) -> np.array:
        pass

    @abstractmethod
    def classes(self) -> list:
        pass

    # feature importance not an abstract. Not all model has feature importance.



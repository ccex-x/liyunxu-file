import pandas as pd
from sklearn import metrics


def get_confusion_mat(y_trues, preds, labels=None, is_ratio: bool = False):
    cf_mat = metrics.confusion_matrix(y_trues, preds, labels=labels)
    if is_ratio:
        cf_mat = cf_mat / cf_mat.sum()

    return cf_mat


def get_score_dict(y_trues, preds, labels=None, is_ratio: bool = False):
    cf_mat = get_confusion_mat(y_trues, preds, labels, is_ratio)

    score_dict = {"precision": [], "recall": [], "F1": []}
    for ii in range(len(cf_mat)):
        ii_precision = cf_mat[ii, ii] / cf_mat[:, ii].sum()
        ii_recall = cf_mat[ii, ii] / cf_mat[ii].sum()
        score_dict["precision"].append(ii_precision)
        score_dict["recall"].append(ii_recall)
        score_dict["F1"].append(2*ii_precision*ii_recall / (ii_precision+ii_recall))

    return score_dict


def get_classification_report(*arrays, class_names=None, col_multi_indexes=None):
    """
    arrays: y_train, y_train_pred, y_test, y_test_pred
    :param class_names:
    :param col_multi_indexes:
    :return:
    """
    report_lst = []

    for labels, preds in zip(arrays[::2], arrays[1::2]):
        score_dict = get_score_dict(labels, preds, class_names)
        report_lst.append(pd.DataFrame.from_dict(score_dict))

    report = pd.concat(report_lst, axis=1, keys=col_multi_indexes)
    if class_names is not None:
        report.index = class_names

    return report

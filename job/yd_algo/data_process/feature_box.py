import numpy as np

from yd_algo.utils import math


def has_minus_one(x):
    return -1 in x


def mean_abs_dev(x):
    return abs(x-x.mean()).mean()


def max_abs_z_score(x):
    return abs(x-x.mean()).max()


def peak_to_peak_z_score(x):
    return max(x) - min(x)


def zero_crossing_rate(x):
    mean = x.mean()
    zero_crossings = np.where(np.diff(np.sign(x-mean)))[0]
    return len(zero_crossings) / len(x)


def abs_z_score_over_threshold(x, threshold=3):
    return np.sum(abs(x-x.mean()) > threshold)


def peak_freq(x):
    # 峰值频率
    freq, y_magnitude = math.fourier_transform(x, fs=None)
    max_index = np.argmax(y_magnitude)
    f_max = freq[max_index]

    return f_max


def freq_variance(x):
    # 均方频率
    freq, y_magnitude = math.fourier_transform(x, fs=None)
    # 计算重心频率
    numerator = np.sum(freq * y_magnitude)
    denominator = np.sum(y_magnitude)
    f_centroid = numerator / denominator

    # 计算方差频率
    return np.sum((freq - f_centroid) ** 2 * y_magnitude) / np.sum(y_magnitude)


def centroid_freq(x):
    # 重心频率
    freq, y_magnitude = math.fourier_transform(x, fs=None)
    centroid = freq * y_magnitude
    centroid = centroid.sum() / y_magnitude.sum()
    return centroid

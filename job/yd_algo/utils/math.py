from scipy import stats
import numpy as np


def compare_dist(arr1, arr2):
    # True: 分布存在差异，False: 不能拒绝分布相同的假设
    return stats.ks_2samp(arr1, arr2).pvalue < 0.05


def compare_std(arr1, arr2):
    # True: 方差存在差异，False: 不能拒绝分布相同的假设
    return stats.levene(arr1, arr2)[1] < 0.05


def cosine_similarity_matrix(A, B):
    # 计算点积
    dot_product = np.sum(A * B, axis=1)

    # 计算行范数
    norm_A = np.linalg.norm(A, axis=1)
    norm_B = np.linalg.norm(B, axis=1)

    # 计算余弦相似度
    cosine_similarity = dot_product / (norm_A * norm_B)

    return cosine_similarity


def fourier_transform(x, fs=None):
    # TODO: 后续确定采样频率提升对误报识别有效后再将fs按实际的采样频率计算
    n = len(x)
    if fs is None:
        fs = n
    spectrum = np.fft.rfft(x)

    freqs = np.fft.rfftfreq(n, 1 / fs)

    return freqs, np.abs(spectrum)

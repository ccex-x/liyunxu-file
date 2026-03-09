def find_lower(x, val_lst):
    left, right = 0, len(val_lst) - 1
    if x <= val_lst[left]:
        return 0
    if x > val_lst[right]:
        return -1
    while val_lst[left] <= val_lst[right]:
        mid = (left + right) // 2
        if val_lst[mid - 1] < x <= val_lst[mid]:
            return mid
        elif x >= val_lst[mid]:
            left = mid + 1
        else:
            right = mid - 1
    return -1


def find_interval(x, val_lst, _range):
    """找到在val_lst中覆盖[x, x+_range]的[a, b)左闭右开的索引区间"""
    lower = find_lower(x, val_lst)
    if lower == -1 or x + _range < val_lst[0]:
        return None
    for idx, _val in enumerate(val_lst[lower:]):
        if x + _range < _val:
            return lower, lower+idx+1
    return lower, len(val_lst)
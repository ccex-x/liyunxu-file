# setup.py
from distutils.core import setup
import py2exe

setup(
    console=['main.py'],   # 如果是图形界面程序，用 windows=['main.py']
)

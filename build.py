# -*- coding: utf-8 -*-
"""构建脚本：将源码打包为单文件 exe，直接输出到源码文件夹并替换旧 exe。"""
import os
import sys
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = HERE
NAME = "ALiaoSha-File-DisguiseMaster"
DIST = os.path.join(HERE, "dist")
BUILD = os.path.join(HERE, "build")
SPEC = os.path.join(HERE, NAME + ".spec")

os.makedirs(OUT, exist_ok=True)

cmd = [
    sys.executable, "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onefile",
    "--windowed",
    "--name", NAME,
    "--distpath", DIST,
    "--workpath", BUILD,
    "--specpath", HERE,
    "--hidden-import", "PyQt5.sip",
    "--collect-submodules", "PyQt5",
    "--icon", os.path.join(HERE, "icon.ico"),
    "--add-data", os.path.join(HERE, "logo.png") + os.pathsep + ".",
    "--add-data", os.path.join(HERE, "about_logo.png") + os.pathsep + ".",
    os.path.join(HERE, "main.py"),
]

print("[1/3] 正在打包...")
subprocess.check_call(cmd, cwd=HERE)

src = os.path.join(DIST, NAME + ".exe")
dst = os.path.join(OUT, NAME + ".exe")
print("[2/3] 复制 exe 到源码文件夹（替换旧版）...")
shutil.copy2(src, dst)

print("[3/3] 清理临时文件...")
for p in (DIST, BUILD, SPEC):
    if os.path.isdir(p):
        shutil.rmtree(p, ignore_errors=True)
    elif os.path.isfile(p):
        try:
            os.remove(p)
        except OSError:
            pass

print("完成：", dst)

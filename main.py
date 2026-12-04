# -*- coding: utf-8 -*-
"""
ALiaoSha-File-DisguiseMaster
把图片与文件合并成"看起来是图片、解压软件打开是压缩包"的伪装文件，并支持反向拆解。
"""

import io
import os
import sys
import shutil
import struct
import zipfile
from datetime import datetime

from PIL import Image

from PyQt5.QtCore import Qt, QSettings, QThread, pyqtSignal
from PyQt5.QtGui import QIcon, QPixmap, QFont
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QDialog, QVBoxLayout, QHBoxLayout,
    QGroupBox, QPushButton, QLabel, QLineEdit, QFileDialog, QListWidget,
    QListWidgetItem, QAbstractItemView, QCheckBox, QProgressBar,
    QPlainTextEdit, QTabWidget, QMessageBox, QStatusBar, QFrame, QAction
)

APP_NAME = "ALiaoSha-File-DisguiseMaster"
APP_VERSION = "1.0.0"
AUTHOR = "ALiaoSha"
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")
ZIP_LOCAL = b"PK\x03\x04"
ZIP_CENTRAL = b"PK\x01\x02"
ZIP_EOCD = b"PK\x05\x06"
ZIP64_EOCD = b"PK\x06\x06"


def resource_path(relative):
    """兼容源码运行与 PyInstaller 打包后的资源路径。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


# ============================================================
# 核心逻辑：图片 + ZIP 数据 -> 伪装图片
# ============================================================

def validate_cover(path):
    """校验封面图片，返回 (格式, 尺寸)。"""
    if not os.path.isfile(path):
        raise FileNotFoundError("封面图片不存在：" + path)
    try:
        with Image.open(path) as im:
            fmt = (im.format or "").upper()
            size = im.size
            im.verify()
    except Exception as exc:
        raise ValueError("封面图片无法识别，请换一张 PNG / JPG 图片：" + str(exc)) from exc
    if fmt not in ("PNG", "JPEG", "BMP", "GIF", "WEBP"):
        raise ValueError("暂不支持该图片格式：" + str(fmt))
    return fmt, size


def safe_arcname(name):
    """清理压缩包内文件名，去掉盘符、父目录跳转等危险片段。"""
    parts = [p for p in str(name).replace("\\", "/").split("/")
             if p and p not in (".", "..")]
    return "/".join(parts) or "未命名文件"


def unique_name(name, used):
    """重名时自动加序号，避免覆盖。"""
    if name not in used:
        used.add(name)
        return name
    base, ext = os.path.splitext(name)
    index = 2
    while "{}（{}）{}".format(base, index, ext) in used:
        index += 1
    result = "{}（{}）{}".format(base, index, ext)
    used.add(result)
    return result


def build_payload_zip(payloads, flatten_zip=True, cb=None):
    """把要隐藏的文件写入内存压缩包；可选把 ZIP 展开到外层。"""
    buffer = io.BytesIO()
    used = set()
    total = max(1, len(payloads))
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for index, path in enumerate(payloads, 1):
            if not os.path.isfile(path):
                raise FileNotFoundError("要隐藏的文件不存在：" + path)
            if flatten_zip and zipfile.is_zipfile(path):
                # 先完整读出内部文件；加密 ZIP / 不支持的算法会自动回退为保留整个压缩包
                blobs = None
                try:
                    with zipfile.ZipFile(path, "r") as inner:
                        members = [i for i in inner.infolist() if not i.is_dir()]
                        blobs = [(i.filename, inner.read(i)) for i in members]
                except Exception:
                    blobs = None
                if blobs:
                    for name, data in blobs:
                        arc = unique_name(safe_arcname(name), used)
                        zf.writestr(arc, data, compress_type=zipfile.ZIP_DEFLATED)
                else:
                    arc = unique_name(safe_arcname(os.path.basename(path)), used)
                    zf.write(path, arc)
            else:
                arc = unique_name(safe_arcname(os.path.basename(path)), used)
                zf.write(path, arc)
            if cb:
                cb(int(index * 80 / total), "正在打包：" + os.path.basename(path))
    if not used:
        raise ValueError("没有可写入的文件（加入的压缩包可能是空的）")
    if cb:
        cb(85, "内部压缩包已生成")
    return buffer.getvalue()


def patch_zip_offsets(zdata, prefix_len):
    """
    把 ZIP 内部记录的文件位置改成相对整个文件的绝对位置。
    这样 Windows 自带解压、7-Zip、WinRAR 都能直接识别"图片前缀 + ZIP"。
    """
    data = bytearray(zdata)
    eocd = data.rfind(ZIP_EOCD)
    if eocd < 0:
        raise ValueError("内部压缩数据损坏（找不到结束标记）")
    if ZIP64_EOCD in data[max(0, eocd - 120):eocd + 22]:
        raise ValueError("文件超过 4GB，暂不支持伪装")
    cd_size = struct.unpack_from("<I", data, eocd + 12)[0]
    cd_offset = struct.unpack_from("<I", data, eocd + 16)[0]
    if cd_offset + cd_size > eocd:
        raise ValueError("内部压缩数据损坏（目录位置异常）")

    pos = cd_offset
    end = cd_offset + cd_size
    count = 0
    while pos + 46 <= end and bytes(data[pos:pos + 4]) == ZIP_CENTRAL:
        name_len, extra_len, comment_len = struct.unpack_from("<HHH", data, pos + 28)
        local_offset = struct.unpack_from("<I", data, pos + 42)[0]
        struct.pack_into("<I", data, pos + 42, local_offset + prefix_len)
        pos += 46 + name_len + extra_len + comment_len
        count += 1
    if count == 0:
        raise ValueError("内部压缩数据损坏（目录为空）")
    struct.pack_into("<I", data, eocd + 16, cd_offset + prefix_len)
    return bytes(data), count


def merge_files(cover_path, payloads, output_path, flatten_zip=True, cb=None):
    """生成伪装图片：原始图片字节 + 修正过偏移的 ZIP 字节。"""
    fmt, size = validate_cover(cover_path)
    if cb:
        cb(5, "正在读取封面图片：" + os.path.basename(cover_path))
    with open(cover_path, "rb") as fh:
        cover = fh.read()
    zdata = build_payload_zip(payloads, flatten_zip=flatten_zip, cb=cb)
    patched, count = patch_zip_offsets(zdata, len(cover))
    with open(output_path, "wb") as fh:
        fh.write(cover)
        fh.write(patched)
    if cb:
        cb(100, "合并完成")
    return {
        "output": output_path,
        "cover_format": fmt,
        "cover_size": size,
        "count": count,
        "total_size": os.path.getsize(output_path),
    }


def find_zip_offset(data):
    """在图片字节里找出 ZIP 数据的起点（兼容修正过偏移和未修正的 ZIP）。"""
    eocd = data.rfind(ZIP_EOCD)
    if eocd >= 22:
        try:
            cd_size = struct.unpack_from("<I", data, eocd + 12)[0]
            cd_offset = struct.unpack_from("<I", data, eocd + 16)[0]
            concat = eocd - cd_size - cd_offset
            if (0 <= cd_offset + 46 <= len(data)
                    and bytes(data[cd_offset:cd_offset + 4]) == ZIP_CENTRAL):
                recorded = struct.unpack_from("<I", data, cd_offset + 42)[0]
                start = recorded + concat
                if 0 <= start < eocd and bytes(data[start:start + 4]) == ZIP_LOCAL:
                    with zipfile.ZipFile(io.BytesIO(data)) as zf:
                        if zf.namelist():
                            return start
        except Exception:
            pass

    # 兜底：逐个尝试 PK 标记，要求能真正读出第一个文件
    pos = data.find(ZIP_LOCAL)
    tried = 0
    while pos >= 0 and tried < 300:
        tried += 1
        try:
            with zipfile.ZipFile(io.BytesIO(data[pos:])) as zf:
                infos = zf.infolist()
                if infos:
                    with zf.open(infos[0]) as src:
                        src.read(1)
                    return pos
        except Exception:
            pass
        pos = data.find(ZIP_LOCAL, pos + 4)
    raise ValueError("没有在这张图片里找到可识别的压缩包数据")


def image_ext_from_bytes(blob):
    try:
        with Image.open(io.BytesIO(blob)) as im:
            fmt = (im.format or "").upper()
    except Exception:
        return ".img"
    return {"JPEG": ".jpg", "PNG": ".png", "BMP": ".bmp",
            "GIF": ".gif", "WEBP": ".webp"}.get(fmt, "." + fmt.lower() if fmt else ".img")


def analyze_disguised(path, cb=None):
    """读取伪装图片信息：封面格式、内部文件列表。"""
    if not os.path.isfile(path):
        raise FileNotFoundError("文件不存在：" + path)
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = (im.format or "?").upper()
            size = im.size
            im.verify()
    except Exception as exc:
        raise ValueError("这个文件不是有效的图片：" + str(exc)) from exc
    offset = find_zip_offset(data)
    entries = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            entries.append({
                "name": info.filename,
                "size": info.file_size,
                "compressed": info.compress_size,
                "date": "%04d-%02d-%02d" % info.date_time[:3],
            })
    if cb:
        cb(100, "读取完成")
    return {
        "path": path,
        "zip_offset": offset,
        "cover_format": fmt,
        "cover_size": size,
        "entries": entries,
        "total_size": len(data),
    }


def safe_join(dest, name):
    """导出时防止 ../ 之类的路径跳出目标文件夹。"""
    parts = [p for p in str(name).replace("\\", "/").split("/")
             if p and p not in (".", "..")]
    if not parts:
        raise ValueError("非法的文件名：" + str(name))
    root = os.path.abspath(dest)
    target = os.path.abspath(os.path.join(root, *parts))
    try:
        same_root = os.path.commonpath([root, target]) == root
    except ValueError:
        same_root = False
    if not same_root:
        raise ValueError("文件名包含非法路径：" + str(name))
    return target


def extract_disguised(path, dest_dir, selected=None, save_cover=True, cb=None):
    """导出内部文件，可选同时导出封面图片。"""
    with open(path, "rb") as fh:
        data = fh.read()
    offset = find_zip_offset(data)
    os.makedirs(dest_dir, exist_ok=True)
    written = []
    with zipfile.ZipFile(path) as zf:
        infos = [i for i in zf.infolist()
                 if not i.is_dir() and (selected is None or i.filename in selected)]
        if not infos and not save_cover:
            raise ValueError("没有选中要导出的文件")
        total = max(1, len(infos) + (1 if save_cover else 0))
        for index, info in enumerate(infos, 1):
            target = safe_join(dest_dir, info.filename)
            parent = os.path.dirname(target)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            written.append(target)
            if cb:
                cb(int(index * 90 / total), "正在导出：" + os.path.basename(target))
    if save_cover:
        name = "封面图_" + os.path.splitext(os.path.basename(path))[0]
        name += image_ext_from_bytes(data[:offset])
        target = safe_join(dest_dir, name)
        with open(target, "wb") as fh:
            fh.write(data[:offset])
        written.append(target)
        if cb:
            cb(95, "正在导出封面图片")
    if cb:
        cb(100, "导出完成")
    return written


def human_size(num):
    value = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return "{:.1f} {}".format(value, unit) if unit != "B" else "{} B".format(int(value))
        value /= 1024
    return str(num)


# ============================================================
# 关于窗口（沿用 ALiaoSha-Capture-Palette 的版式，只换 logo 和文案）
# ============================================================

class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于 " + APP_NAME)
        self.setWindowIcon(QIcon(resource_path("logo.png")))
        self.setFixedSize(440, 560)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.init_ui()

    def init_ui(self):
        root = QVBoxLayout(self)
        root.setAlignment(Qt.AlignCenter)
        root.setContentsMargins(36, 24, 36, 24)
        root.setSpacing(8)

        logo = QLabel()
        logo.setPixmap(QPixmap(resource_path("about_logo.png")).scaled(
            170, 170, Qt.KeepAspectRatio, Qt.SmoothTransformation
        ))
        logo.setAlignment(Qt.AlignCenter)
        root.addWidget(logo)

        title = QLabel(APP_NAME)
        title.setFont(QFont("Microsoft YaHei", 17, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        root.addWidget(title)

        ver = QLabel(APP_VERSION)
        ver.setFont(QFont("Microsoft YaHei", 10))
        ver.setStyleSheet("color: #777;")
        ver.setAlignment(Qt.AlignCenter)
        root.addWidget(ver)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #DDD;")
        root.addWidget(line)

        info = QLabel(
            "作者：" + AUTHOR + "\n\n"
            "一款把文件伪装成图片的轻量工具：\n"
            "可将图片与任意文件合并为单张图片；\n"
            "视频、音频、文档等都能藏进去；\n"
            "伪装后的图片仍可正常查看；\n"
            "改后缀为 .zip 即可用解压软件打开；\n"
            "也可拆出封面图与原始文件。"
        )
        info.setFont(QFont("Microsoft YaHei", 10))
        info.setAlignment(Qt.AlignCenter)
        info.setWordWrap(True)
        root.addWidget(info)

        root.addStretch()
        btn = QPushButton("关闭")
        btn.setFixedWidth(110)
        btn.clicked.connect(self.close)
        root.addWidget(btn, alignment=Qt.AlignCenter)


# ============================================================
# 后台任务（避免大文件处理时界面卡死）
# ============================================================

class TaskWorker(QThread):
    progressed = pyqtSignal(int, str)
    succeeded = pyqtSignal(object)
    errored = pyqtSignal(str)

    def __init__(self, func, *args, **kwargs):
        super().__init__()
        self._func = func
        self._args = args
        self._kwargs = kwargs

    def run(self):
        try:
            def cb(value, message=""):
                self.progressed.emit(int(value), str(message))
            result = self._func(*self._args, cb=cb, **self._kwargs)
            self.succeeded.emit(result)
        except Exception as exc:
            self.errored.emit("{}：{}".format(type(exc).__name__, exc))


# ============================================================
# 主窗口
# ============================================================

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource_path("logo.png")))
        self.resize(900, 680)
        self.settings = QSettings("ALIAOSHA", "FileDisguiseMaster")
        self.worker = None
        self.active_mode = "merge"
        self.current_analysis = None
        self.about_dialog = None
        self.setAcceptDrops(True)
        self.init_ui()
        self.setStatusBar(QStatusBar(self))
        self.statusBar().showMessage(
            "封面图 + 任意文件（视频 / 音频 / 压缩包等）→ 伪装图片；改后缀为 .zip 可用解压软件打开；也可以在「拆解导出」里取回文件"
        )

    # ---------- 界面 ----------

    def init_ui(self):
        menubar = self.menuBar()
        act_help = QAction("使用说明", self)
        act_help.triggered.connect(self.show_help)
        menubar.addAction(act_help)
        act_about = QAction("关于", self)
        act_about.triggered.connect(self.show_about)
        menubar.addAction(act_about)

        tabs = QTabWidget()
        tabs.addTab(self.build_merge_tab(), "合并伪装")
        tabs.addTab(self.build_extract_tab(), "拆解导出")
        self.tabs = tabs
        self.setCentralWidget(tabs)

    def build_merge_tab(self):
        widget = QWidget()
        root = QVBoxLayout(widget)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(8)

        group1 = QGroupBox("① 封面图片（生成的文件看起来还是这张图）")
        g1 = QVBoxLayout(group1)
        row1 = QHBoxLayout()
        self.cover_edit = QLineEdit()
        self.cover_edit.setPlaceholderText("选择一张 PNG / JPG / WEBP 图片作为封面")
        btn_cover = QPushButton("浏览...")
        btn_cover.clicked.connect(self.pick_cover)
        row1.addWidget(self.cover_edit)
        row1.addWidget(btn_cover)
        g1.addLayout(row1)
        row_preview = QHBoxLayout()
        self.cover_preview = QLabel("预览")
        self.cover_preview.setFixedSize(96, 96)
        self.cover_preview.setAlignment(Qt.AlignCenter)
        self.cover_preview.setStyleSheet("border:1px solid #DDD;background:#FAFAFA;color:#999;")
        self.cover_info = QLabel("未选择图片")
        self.cover_info.setWordWrap(True)
        row_preview.addWidget(self.cover_preview)
        row_preview.addWidget(self.cover_info, 1)
        row_preview.addStretch()
        g1.addLayout(row_preview)
        root.addWidget(group1)

        group2 = QGroupBox("② 要藏进去的文件（视频 / 音频 / 压缩包 / 任意文件，可多选，也可直接拖进窗口）")
        g2 = QVBoxLayout(group2)
        self.payload_list = QListWidget()
        self.payload_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.payload_list.setMinimumHeight(150)
        g2.addWidget(self.payload_list)
        row2 = QHBoxLayout()
        btn_add = QPushButton("添加文件")
        btn_add.clicked.connect(self.pick_payloads)
        btn_remove = QPushButton("移除选中")
        btn_remove.clicked.connect(self.remove_payloads)
        btn_clear = QPushButton("清空")
        btn_clear.clicked.connect(self.payload_list.clear)
        row2.addWidget(btn_add)
        row2.addWidget(btn_remove)
        row2.addWidget(btn_clear)
        row2.addStretch()
        g2.addLayout(row2)
        self.cb_flatten = QCheckBox(
            "把 ZIP 压缩包展开到外层（打开伪装图就能直接看到压缩包里的文件）"
        )
        self.cb_flatten.setChecked(True)
        self.cb_flatten.setToolTip("取消勾选则把压缩包本身当作一个文件藏进去")
        g2.addWidget(self.cb_flatten)
        root.addWidget(group2)

        group3 = QGroupBox("③ 输出位置")
        g3 = QHBoxLayout(group3)
        self.merge_out_edit = QLineEdit()
        self.merge_out_edit.setPlaceholderText("留空则自动保存在封面图片旁边，文件名加「_伪装」")
        btn_out = QPushButton("浏览...")
        btn_out.clicked.connect(self.pick_merge_output)
        g3.addWidget(self.merge_out_edit)
        g3.addWidget(btn_out)
        root.addWidget(group3)

        row4 = QHBoxLayout()
        self.btn_merge = QPushButton("开始合并")
        self.btn_merge.setFixedHeight(38)
        self.btn_merge.setFont(QFont("Microsoft YaHei", 11, QFont.Bold))
        self.btn_merge.setStyleSheet(
            "QPushButton{background:#B70000;color:white;border-radius:6px;}"
            "QPushButton:disabled{background:#DDD;color:#888;}"
        )
        self.btn_merge.clicked.connect(self.start_merge)
        row4.addWidget(self.btn_merge)
        root.addLayout(row4)

        self.merge_progress = QProgressBar()
        self.merge_progress.setRange(0, 100)
        self.merge_progress.setValue(0)
        root.addWidget(self.merge_progress)
        self.merge_log = QPlainTextEdit()
        self.merge_log.setReadOnly(True)
        self.merge_log.setMaximumHeight(88)
        root.addWidget(self.merge_log)
        return widget

    def build_extract_tab(self):
        widget = QWidget()
        root = QVBoxLayout(widget)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(8)

        group1 = QGroupBox("① 选择伪装图片并读取内部文件")
        g1 = QVBoxLayout(group1)
        row1 = QHBoxLayout()
        self.extract_edit = QLineEdit()
        self.extract_edit.setPlaceholderText("选择之前生成的伪装图片（png / jpg 等）")
        btn_src = QPushButton("浏览...")
        btn_src.clicked.connect(self.pick_extract_source)
        self.btn_analyze = QPushButton("读取内容")
        self.btn_analyze.clicked.connect(self.start_analyze)
        row1.addWidget(self.extract_edit)
        row1.addWidget(btn_src)
        row1.addWidget(self.btn_analyze)
        g1.addLayout(row1)
        self.extract_list = QListWidget()
        self.extract_list.setMinimumHeight(220)
        g1.addWidget(self.extract_list)
        row2 = QHBoxLayout()
        btn_all = QPushButton("全选")
        btn_all.clicked.connect(lambda: self.check_all(True))
        btn_none = QPushButton("全不选")
        btn_none.clicked.connect(lambda: self.check_all(False))
        row2.addWidget(btn_all)
        row2.addWidget(btn_none)
        row2.addStretch()
        g1.addLayout(row2)
        root.addWidget(group1)

        group2 = QGroupBox("② 导出到哪里")
        g2 = QHBoxLayout(group2)
        self.extract_out_edit = QLineEdit()
        self.extract_out_edit.setPlaceholderText("留空则在伪装图片旁边新建「_拆解」文件夹")
        btn_dest = QPushButton("浏览...")
        btn_dest.clicked.connect(self.pick_extract_output)
        g2.addWidget(self.extract_out_edit)
        g2.addWidget(btn_dest)
        root.addWidget(group2)

        row3 = QHBoxLayout()
        self.btn_export_selected = QPushButton("导出选中")
        self.btn_export_selected.setFixedHeight(36)
        self.btn_export_selected.clicked.connect(lambda: self.start_extract(False))
        self.btn_export_all = QPushButton("全部导出")
        self.btn_export_all.setFixedHeight(36)
        self.btn_export_all.clicked.connect(lambda: self.start_extract(True))
        self.btn_export_cover = QPushButton("只存封面图")
        self.btn_export_cover.setFixedHeight(36)
        self.btn_export_cover.clicked.connect(self.start_extract_cover)
        row3.addWidget(self.btn_export_selected)
        row3.addWidget(self.btn_export_all)
        row3.addWidget(self.btn_export_cover)
        row3.addStretch()
        root.addLayout(row3)

        self.cb_save_cover = QCheckBox("导出文件时一并保存封面图片")
        self.cb_save_cover.setChecked(True)
        root.addWidget(self.cb_save_cover)

        self.extract_progress = QProgressBar()
        self.extract_progress.setRange(0, 100)
        self.extract_progress.setValue(0)
        root.addWidget(self.extract_progress)
        self.extract_log = QPlainTextEdit()
        self.extract_log.setReadOnly(True)
        self.extract_log.setMaximumHeight(88)
        root.addWidget(self.extract_log)
        return widget

    # ---------- 文件选择 ----------

    def last_dir(self):
        value = self.settings.value("lastDir", "", type=str)
        return value if value and os.path.isdir(value) else os.path.expanduser("~")

    def remember_dir(self, path):
        folder = os.path.dirname(os.path.abspath(path)) if os.path.isfile(path) else path
        if folder and os.path.isdir(folder):
            self.settings.setValue("lastDir", folder)

    def pick_cover(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择封面图片", self.last_dir(),
            "图片文件 (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;所有文件 (*.*)"
        )
        if path:
            self.set_cover(path)

    def set_cover(self, path):
        self.cover_edit.setText(path)
        self.remember_dir(path)
        try:
            fmt, size = validate_cover(path)
            pix = QPixmap(path)
            self.cover_preview.setPixmap(
                pix.scaled(92, 92, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
            self.cover_info.setText(
                "格式：{}\n尺寸：{} × {}".format(fmt, size[0], size[1])
            )
        except Exception as exc:
            self.cover_preview.setText("预览失败")
            self.cover_info.setText(str(exc))

    def pick_payloads(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择要藏进去的文件（可多选：视频 / 音频 / 压缩包等）", self.last_dir(), "所有文件 (*.*)"
        )
        self.add_payloads(paths)

    def add_payloads(self, paths):
        for path in paths:
            if path and os.path.isfile(path):
                self.payload_list.addItem(path)
                self.remember_dir(path)
        if paths:
            self.merge_log.appendPlainText("已添加 {} 个文件".format(len(paths)))

    def remove_payloads(self):
        for item in self.payload_list.selectedItems():
            self.payload_list.takeItem(self.payload_list.row(item))

    def pick_merge_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "保存到", self.last_dir(), "图片文件 (*.png *.jpg *.jpeg)"
        )
        if path:
            self.merge_out_edit.setText(path)

    def pick_extract_source(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择伪装图片", self.last_dir(), "图片文件 (*.*)"
        )
        if path:
            self.extract_edit.setText(path)
            self.remember_dir(path)
            self.extract_out_edit.setText(
                os.path.join(os.path.dirname(path),
                             os.path.splitext(os.path.basename(path))[0] + "_拆解")
            )

    def pick_extract_output(self):
        folder = QFileDialog.getExistingDirectory(self, "选择导出文件夹", self.last_dir())
        if folder:
            self.extract_out_edit.setText(folder)

    def check_all(self, checked):
        state = Qt.Checked if checked else Qt.Unchecked
        for index in range(self.extract_list.count()):
            self.extract_list.item(index).setCheckState(state)

    # ---------- 拖拽 ----------

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.toLocalFile()]
        if not paths:
            return
        if self.tabs.currentIndex() == 0:
            images = [p for p in paths if p.lower().endswith(IMAGE_EXTS)]
            others = [p for p in paths if p not in images]
            if images and not self.cover_edit.text().strip():
                self.set_cover(images.pop(0))
            self.add_payloads(images + others)
        else:
            self.extract_edit.setText(paths[0])
            self.remember_dir(paths[0])
            self.extract_out_edit.setText(
                os.path.join(os.path.dirname(paths[0]),
                             os.path.splitext(os.path.basename(paths[0]))[0] + "_拆解")
            )

    # ---------- 任务调度 ----------

    def run_task(self, func, *args, on_success=None, **kwargs):
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, "提示", "上一个任务还在进行中，请稍等")
            return
        worker = TaskWorker(func, *args, **kwargs)
        self.worker = worker
        worker.progressed.connect(self.on_progress)

        def done(result):
            self.worker = None
            self.set_busy(False)
            if on_success:
                on_success(result)

        def failed(message):
            self.worker = None
            self.set_busy(False)
            self.on_progress(0, "失败：" + message)
            QMessageBox.critical(self, "出错了", message)

        worker.succeeded.connect(done)
        worker.errored.connect(failed)
        self.set_busy(True)
        worker.start()

    def set_busy(self, busy):
        for button in (self.btn_merge, self.btn_analyze,
                       self.btn_export_selected, self.btn_export_all,
                       self.btn_export_cover):
            button.setEnabled(not busy)

    def on_progress(self, value, message=""):
        if self.active_mode == "merge":
            bar, log = self.merge_progress, self.merge_log
        else:
            bar, log = self.extract_progress, self.extract_log
        bar.setValue(int(value))
        if message:
            log.appendPlainText(message)

    # ---------- 合并 ----------

    def start_merge(self):
        cover = self.cover_edit.text().strip()
        payloads = [self.payload_list.item(i).text()
                    for i in range(self.payload_list.count())]
        if not cover or not os.path.isfile(cover):
            QMessageBox.warning(self, "提示", "请先选择一张封面图片")
            return
        if not payloads:
            QMessageBox.warning(self, "提示", "请至少添加一个要藏进去的文件")
            return
        output = self.merge_out_edit.text().strip()
        if not output:
            base = os.path.splitext(os.path.basename(cover))[0]
            ext = os.path.splitext(cover)[1] or ".png"
            output = os.path.join(os.path.dirname(cover), base + "_伪装" + ext)
            self.merge_out_edit.setText(output)
        if os.path.abspath(output) == os.path.abspath(cover):
            QMessageBox.warning(self, "提示", "输出文件不能覆盖封面图片本身")
            return
        if os.path.exists(output):
            reply = QMessageBox.question(
                self, "确认覆盖", "文件已存在，覆盖它吗？\n" + output,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                return
        parent = os.path.dirname(os.path.abspath(output))
        if parent and not os.path.isdir(parent):
            QMessageBox.warning(self, "提示", "输出文件夹不存在：" + parent)
            return

        self.active_mode = "merge"
        self.merge_log.clear()
        self.merge_progress.setValue(0)
        self.run_task(
            merge_files, cover, payloads, output,
            flatten_zip=self.cb_flatten.isChecked(),
            on_success=self.on_merge_done
        )

    def on_merge_done(self, result):
        self.merge_progress.setValue(100)
        self.merge_log.appendPlainText(
            "完成：{}（隐藏 {} 个文件，总大小 {}）".format(
                result["output"], result["count"], human_size(result["total_size"])
            )
        )
        QMessageBox.information(
            self, "合并完成",
            "已生成：\n{}\n\n图片可正常打开；复制一份并把后缀改成 .zip，"
            "就能用解压软件查看里面的文件。".format(result["output"])
        )

    # ---------- 拆解 ----------

    def start_analyze(self):
        path = self.extract_edit.text().strip()
        if not path or not os.path.isfile(path):
            QMessageBox.warning(self, "提示", "请先选择伪装图片")
            return
        self.active_mode = "extract"
        self.extract_log.clear()
        self.extract_progress.setValue(0)
        self.extract_list.clear()
        self.current_analysis = None
        self.run_task(analyze_disguised, path, on_success=self.on_analyze_done)

    def on_analyze_done(self, result):
        self.current_analysis = result
        self.extract_list.clear()
        for entry in result["entries"]:
            item = QListWidgetItem("{}    ({})".format(
                entry["name"], human_size(entry["size"])))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            item.setData(Qt.UserRole, entry["name"])
            self.extract_list.addItem(item)
        self.extract_log.appendPlainText(
            "封面：{} {}，内部共 {} 个文件，ZIP 数据起点：{} 字节".format(
                result["cover_format"], result["cover_size"],
                len(result["entries"]), result["zip_offset"]
            )
        )

    def extract_destination(self):
        dest = self.extract_out_edit.text().strip()
        if dest:
            return dest
        src = self.extract_edit.text().strip()
        dest = os.path.join(
            os.path.dirname(src),
            os.path.splitext(os.path.basename(src))[0] + "_拆解"
        )
        self.extract_out_edit.setText(dest)
        return dest

    def start_extract(self, all_files):
        path = self.extract_edit.text().strip()
        if not path or not os.path.isfile(path):
            QMessageBox.warning(self, "提示", "请先选择伪装图片")
            return
        selected = None
        if not all_files:
            selected = [self.extract_list.item(i).data(Qt.UserRole)
                        for i in range(self.extract_list.count())
                        if self.extract_list.item(i).checkState() == Qt.Checked]
            if not selected and not self.cb_save_cover.isChecked():
                QMessageBox.warning(self, "提示", "请至少勾选一个文件")
                return
        dest = self.extract_destination()
        self.active_mode = "extract"
        self.extract_progress.setValue(0)
        self.run_task(
            extract_disguised, path, dest,
            selected=selected, save_cover=self.cb_save_cover.isChecked(),
            on_success=self.on_extract_done
        )

    def start_extract_cover(self):
        path = self.extract_edit.text().strip()
        if not path or not os.path.isfile(path):
            QMessageBox.warning(self, "提示", "请先选择伪装图片")
            return
        dest = self.extract_destination()
        self.active_mode = "extract"
        self.extract_progress.setValue(0)
        self.run_task(
            extract_disguised, path, dest,
            selected=[], save_cover=True, on_success=self.on_extract_done
        )

    def on_extract_done(self, paths):
        self.extract_progress.setValue(100)
        folder = os.path.dirname(paths[0]) if paths else ""
        self.extract_log.appendPlainText(
            "完成：共导出 {} 个文件到 {}".format(len(paths), folder)
        )
        QMessageBox.information(
            self, "导出完成", "共导出 {} 个文件：\n{}".format(len(paths), folder)
        )

    # ---------- 菜单 ----------

    def show_about(self):
        if self.about_dialog is None:
            self.about_dialog = AboutDialog(self)
        self.about_dialog.show()
        self.about_dialog.raise_()
        self.about_dialog.activateWindow()

    def show_help(self):
        QMessageBox.information(
            self, "使用说明",
            "1. 在「合并伪装」里选一张封面图片，再添加视频、音频、压缩包或其他文件。\n"
            "2. 点「开始合并」，得到一张看起来正常的图片。\n"
            "3. 把生成文件复制一份，后缀改成 .zip，即可用解压软件打开。\n"
            "4. 在「拆解导出」里打开伪装图片，可勾选导出内部文件，也可以只保存封面图。\n\n"
            "提示：也可以直接把文件拖进窗口。"
        )


def main():
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(resource_path("logo.png")))
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()

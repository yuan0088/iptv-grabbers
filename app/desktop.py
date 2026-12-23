# -*- coding: utf-8 -*-
"""IPTV 组播源探测工具 - PySide6 桌面界面。无浏览器、无 Web 服务。"""
import json
import os
import sys
import threading

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QGroupBox, QLabel, QLineEdit, QSpinBox, QPushButton, QTableWidget,
    QTableWidgetItem, QProgressBar, QTextEdit, QFileDialog, QMessageBox,
    QAbstractItemView, QHeaderView, QComboBox,
)

import probe

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(APP_DIR)
CHANNELS_PATH = os.path.join(ROOT_DIR, 'data', 'iptv_channels.json')
CONFIG_PATH = os.path.join(ROOT_DIR, 'data', 'config.json')

# 预置三个常用组播网段。端口范围可按实际网络环境调整，切换时自动填入。
SEG_PRESETS = [
    ('全部三段（一键抓取）',           'ALL',             'ALL'),
    ('239.254.96.x（标清+高清老段）', '239.254.96.0/24', '7980-9616'),
    ('239.69.1.x（高清主力段）',       '239.69.1.0/24',   '8902-11148'),
    ('239.69.2.x（网段三）',            '239.69.2.0/24',   '11154-11490'),
]


def app_path(rel):
    """兼容 PyInstaller 打包后的资源路径。"""
    base = getattr(sys, '_MEIPASS', ROOT_DIR)
    p = os.path.join(base, rel)
    if os.path.exists(p):
        return p
    return os.path.join(ROOT_DIR, rel)


class ScanWorker(QThread):
    progress = Signal(int, int)
    one = Signal(object)
    done = Signal(list)
    log = Signal(str)

    def __init__(self, udpxy, targets, channel_map, workers):
        super().__init__()
        self.udpxy = udpxy
        self.targets = targets
        self.channel_map = channel_map
        self.workers = workers
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    def run(self):
        try:
            results = probe.scan(
                self.udpxy, self.targets, self.channel_map,
                workers=self.workers,
                stop_event=self.stop_event,
                progress_cb=lambda d, t: self.progress.emit(d, t),
                result_cb=lambda r: self.one.emit(r),
            )
            self.done.emit(results)
        except Exception as e:
            self.log.emit('探测异常: %s: %s' % (type(e).__name__, e))
            self.done.emit([])


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('IPTV 组播源探测工具')
        self.resize(1120, 760)
        self.results = []
        self.worker = None
        self.channel_map = {}
        self._load_config()
        self._build_ui()
        self._load_channels()

    # ---------- 配置 ----------
    def _load_config(self):
        self.cfg = {}
        try:
            with open(app_path('data/config.json'), encoding='utf-8') as f:
                self.cfg = json.load(f)
        except Exception:
            pass

    def _save_config(self):
        data = {
            'udpxy': self.ed_udpxy.text().strip(),
            'cidr': self.ed_cidr.text().strip(),
            'ports': self.ed_ports.text().strip(),
            'workers': self.sp_workers.value(),
        }
        try:
            with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ---------- 界面 ----------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # 配置区
        cfg = QGroupBox('探测参数')
        form = QFormLayout()
        self.ed_udpxy = QLineEdit(self.cfg.get('udpxy', '192.168.0.10:10800'))
        self.ed_udpxy.setPlaceholderText('udpxy 地址 host:port，如 192.168.1.1:4022')
        self.cb_seg = QComboBox()
        for label, _, _ in SEG_PRESETS:
            self.cb_seg.addItem(label)
        self.cb_seg.setToolTip('切换后自动填入该段的扫描子网和端口范围；仍可手动改')
        self.ed_cidr = QLineEdit(self.cfg.get('cidr', '239.254.96.0/24'))
        self.ed_cidr.setPlaceholderText('扫描子网 CIDR，如 239.254.96.0/24')
        self.ed_ports = QLineEdit(self.cfg.get('ports', '7980-9616'))
        self.ed_ports.setPlaceholderText('端口列表/范围，逗号分隔')
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(1, 4)
        self.sp_workers.setValue(int(self.cfg.get('workers', 2)))
        form.addRow('udpxy 地址:', self.ed_udpxy)
        form.addRow('网段预设:', self.cb_seg)
        form.addRow('扫描子网:', self.ed_cidr)
        form.addRow('端口列表:', self.ed_ports)
        form.addRow('并发线程:', self.sp_workers)
        self.cb_seg.currentIndexChanged.connect(self.on_seg_changed)
        # 让下拉初始选中与当前配置一致的段
        cur_cidr = self.cfg.get('cidr', '')
        for i, (_, cidr, _) in enumerate(SEG_PRESETS):
            if cidr == cur_cidr:
                self.cb_seg.setCurrentIndex(i)
                break
        cfg.setLayout(form)
        root.addWidget(cfg)

        # 按钮区
        btns = QHBoxLayout()
        self.btn_scan = QPushButton('开始扫描')
        self.btn_stop = QPushButton('停止')
        self.btn_stop.setEnabled(False)
        self.btn_table = QPushButton('扫描频道表全部')
        self.btn_table.setToolTip('只探测 iptv_channels.json 里已有的 ip:port，不盲扫')
        self.btn_load = QPushButton('加载频道表')
        self.btn_m3u = QPushButton('导出 M3U')
        self.btn_txt = QPushButton('导出 TXT')
        self.btn_pure = QPushButton('导出纯组播')
        for b in (self.btn_scan, self.btn_stop, self.btn_table, self.btn_load,
                  self.btn_m3u, self.btn_txt, self.btn_pure):
            btns.addWidget(b)
        root.addLayout(btns)

        self.btn_scan.clicked.connect(self.start_scan)
        self.btn_stop.clicked.connect(self.stop_scan)
        self.btn_table.clicked.connect(self.scan_channel_table)
        self.btn_load.clicked.connect(lambda: self._load_channels(True))
        self.btn_m3u.clicked.connect(lambda: self.export('m3u'))
        self.btn_txt.clicked.connect(lambda: self.export('txt'))
        self.btn_pure.clicked.connect(lambda: self.export('pure'))

        # 进度
        self.bar = QProgressBar()
        self.bar.setValue(0)
        root.addWidget(self.bar)

        # 结果表
        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels(
            ['频道名', '分组', 'IP', '端口', '类型', '状态', '说明', '耗时(s)'])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        for c in range(2, 8):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        root.addWidget(self.table)

        # 日志
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(140)
        root.addWidget(self.log)

        self._log('就绪。填 udpxy 地址，选网段预设后开始扫描；或点「扫描频道表全部」验证已知频道表。')
        self._log('udpxy 需已在局域网运行，且能收到 ITV 组播。')

    # ---------- 频道表 ----------
    def _load_channels(self, ask=False):
        path = None
        if ask:
            path, _ = QFileDialog.getOpenFileName(
                self, '加载频道表', app_path('data/iptv_channels.json'),
                '频道表 (*.json);;所有文件 (*.*)')
        if not path:
            path = app_path('data/iptv_channels.json')
        self.channel_map = probe.load_channels(path)
        self._log('频道表已加载: %d 条 (%s)' % (len(self.channel_map), path))

    # ---------- 扫描 ----------
    def _get_udpxy(self):
        u = self.ed_udpxy.text().strip()
        if '://' in u:
            u = u.split('://', 1)[1]
        u = u.rstrip('/')
        if not u:
            QMessageBox.warning(self, '参数错误', '请填写 udpxy 地址')
            return None
        return u

    def _start_worker(self, targets, note):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, '提示', '正在扫描中')
            return
        udpxy = self._get_udpxy()
        if not udpxy:
            return
        self._save_config()
        self.results = []
        self.table.setRowCount(0)
        self.bar.setMaximum(len(targets))
        self.bar.setValue(0)
        self._log(note)
        self.worker = ScanWorker(udpxy, targets, self.channel_map, self.sp_workers.value())
        self.worker.progress.connect(self.on_progress)
        self.worker.one.connect(self.on_one)
        self.worker.done.connect(self.on_done)
        self.worker.log.connect(self._log)
        self.worker.finished.connect(self._on_worker_finished)
        self.btn_scan.setEnabled(False)
        self.btn_table.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.worker.start()

    def start_scan(self):
        # 输入框保持预设值 → 按端口规律生成精准目标（端口=6×末位+偏移），
        # 避免整段×全端口笛卡尔积爆炸；手动改过 CIDR/端口 → 按手输的扫。
        sel = self.cb_seg.currentIndex()
        use_rule = False
        targets = []
        if sel == 0:
            # 全部三段：合并各段规律目标，去重
            merged = []
            for _, cidr, _ in SEG_PRESETS[1:]:
                seg_prefix = cidr.split('/')[0].rsplit('.', 1)[0]
                merged.extend(probe.rule_targets(seg_prefix))
            targets = list(dict.fromkeys(merged))
            targets.sort(key=lambda t: 0 if t in self.channel_map else 1)
            use_rule = True
        elif 0 <= sel < len(SEG_PRESETS):
            _, pre_cidr, pre_ports = SEG_PRESETS[sel]
            if (self.ed_cidr.text().strip() == pre_cidr and
                    self.ed_ports.text().strip() == pre_ports):
                seg_prefix = pre_cidr.split('/')[0].rsplit('.', 1)[0]
                targets = probe.rule_targets(seg_prefix)
                # 已知频道排在前面，尽快看到结果
                targets.sort(key=lambda t: 0 if t in self.channel_map else 1)
                use_rule = True

        if use_rule:
            note = ('一键抓取全部三段：%d 个目标' % len(targets)) if sel == 0 else \
                   ('按端口规律精准扫描 %s 段：%d 个目标' % (SEG_PRESETS[sel][1], len(targets)))
        else:
            ips, truncated = probe.expand_cidr(self.ed_cidr.text().strip())
            if not ips:
                QMessageBox.warning(self, '参数错误', '扫描子网格式不对')
                return
            ports = probe.parse_ports(self.ed_ports.text().strip())
            if not ports:
                QMessageBox.warning(self, '参数错误', '端口列表为空')
                return
            targets = probe.build_targets(ips, ports, self.channel_map)
            note = '扫描 %d 个地址 x %d 个端口 = %d 个目标' % (len(ips), len(ports), len(targets))
            if truncated or len(targets) > 2000:
                note += '（地址数已达上限 512，建议缩小子网）'
        if len(targets) > 4000:
            QMessageBox.warning(self, '范围过大', '目标超过 4000 个，请缩小子网或端口范围')
            return
        self._start_worker(targets, note)

    def scan_channel_table(self):
        if not self.channel_map:
            QMessageBox.warning(self, '提示', '频道表为空')
            return
        targets = list(self.channel_map.keys())
        self._start_worker(targets, '扫描频道表全部 %d 个已知 ip:port' % len(targets))

    def stop_scan(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self._log('已请求停止，等待在途请求超时...')

    def _on_worker_finished(self):
        self.btn_scan.setEnabled(True)
        self.btn_table.setEnabled(True)
        self.btn_stop.setEnabled(False)

    # ---------- 回调 ----------
    def on_seg_changed(self, idx):
        """切换网段预设：自动把该段的子网和端口范围填入输入框。
        「全部三段」走合并扫描，子网/端口框置空提示，避免误用手动分支。"""
        if idx < 0 or idx >= len(SEG_PRESETS):
            return
        _, cidr, ports = SEG_PRESETS[idx]
        if cidr == 'ALL':
            self.ed_cidr.setText('（全部三段，按端口规律合并扫描）')
            self.ed_ports.setText('（全部三段，按端口规律合并扫描）')
        else:
            self.ed_cidr.setText(cidr)
            self.ed_ports.setText(ports)

    def on_progress(self, d, t):
        self.bar.setValue(d)

    def on_one(self, r):
        self.results.append(r)
        row = self.table.rowCount()
        self.table.insertRow(row)
        vals = [r.channel, r.group, r.ip, str(r.port), r.kind,
                '有效' if r.ok else '无效', r.reason, '%.2f' % r.duration]
        for c, v in enumerate(vals):
            item = QTableWidgetItem(v)
            if c == 5:
                item.setForeground(Qt.green if r.ok else Qt.red)
            self.table.setItem(row, c, item)

    def on_done(self, results):
        ok = sum(1 for r in results if r.ok)
        self._log('探测结束: 共 %d 个，有效 %d 个，无效 %d 个'
                  % (len(results), ok, len(results) - ok))

    # ---------- 导出 ----------
    def export(self, kind):
        if not self.results:
            QMessageBox.information(self, '提示', '还没有探测结果')
            return
        udpxy = self._get_udpxy()
        if not udpxy:
            return
        ext = {'m3u': 'm3u', 'txt': 'txt', 'pure': 'txt'}[kind]
        default = {'m3u': 'iptv.m3u', 'txt': 'iptv.txt', 'pure': 'iptv_pure.txt'}[kind]
        path, _ = QFileDialog.getSaveFileName(self, '保存', default,
                                              '%s 文件 (*.%s)' % (ext.upper(), ext))
        if not path:
            return
        try:
            if kind == 'm3u':
                n = probe.export_m3u(path, self.results, udpxy)
            elif kind == 'txt':
                n = probe.export_txt(path, self.results, udpxy)
            else:
                n = probe.export_pure(path, self.results)
            self._log('已导出 %d 个有效源: %s' % (n, path))
            QMessageBox.information(self, '完成', '已导出 %d 个有效源\n%s' % (n, path))
        except Exception as e:
            QMessageBox.critical(self, '导出失败', str(e))

    def _log(self, msg):
        self.log.append(msg)


def main():
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
桌面悬浮硬件监控小工具
基于 Python + PySide6 开发
功能：实时监控 CPU、内存、网络使用情况
特性：无边框、透明背景、桌面置顶、动态图表、多皮肤、托盘功能
"""

import sys
import os
import time
import math
import json
import winreg
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QMenu, QSystemTrayIcon, QStyle
)
from PySide6.QtCore import (
    Qt, QThread, Signal, QPoint, QTimer, QRect
)
from PySide6.QtGui import (
    QPainter, QColor, QPen, QFont, QBrush, QLinearGradient,
    QPainterPath, QIcon, QAction, QActionGroup
)
import psutil


# ======================================
# 配置管理类
# ======================================
class ConfigManager:
    """配置管理类，负责加载和保存用户配置"""
    
    def __init__(self):
        self.config_dir = Path(__file__).parent
        self.config_file = self.config_dir / "monitor_config.json"
        self.default_config = {
            "refresh_rate": 1.0,           # 刷新频率（秒）
            "theme": "dark",               # 主题：dark, light, tech_blue
            "auto_start": False,           # 开机自启动
            "window_pos": None,            # 窗口位置
        }
        self.config = self.load_config()
    
    def load_config(self):
        """加载配置文件"""
        try:
            if self.config_file.exists():
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                    # 合并默认配置，确保新字段存在
                    for key, value in self.default_config.items():
                        if key not in loaded:
                            loaded[key] = value
                    return loaded
        except Exception:
            pass
        return self.default_config.copy()
    
    def save_config(self):
        """保存配置文件"""
        try:
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)
        except Exception:
            pass
    
    def get(self, key, default=None):
        """获取配置项"""
        return self.config.get(key, default)
    
    def set(self, key, value):
        """设置配置项并保存"""
        self.config[key] = value
        self.save_config()


# ======================================
# 主题配色定义
# ======================================
class ThemeColors:
    """主题配色定义"""
    
    THEMES = {
        "dark": {
            "name": "深色",
            "bg_start": QColor(30, 32, 40, 220),
            "bg_end": QColor(20, 22, 30, 200),
            "border": QColor(80, 85, 100, 150),
            "text_primary": QColor(255, 255, 255),
            "text_secondary": QColor(180, 185, 200),
            "cpu_color": QColor(255, 99, 132),      # 红色系
            "mem_color": QColor(75, 192, 192),      # 青色
            "net_color": QColor(54, 162, 235),      # 蓝色
            "warning_color": QColor(255, 68, 68),   # 预警红色
            "grid_color": QColor(80, 85, 100, 80),
        },
        "light": {
            "name": "浅色",
            "bg_start": QColor(250, 250, 252, 230),
            "bg_end": QColor(240, 242, 245, 210),
            "border": QColor(200, 200, 210, 150),
            "text_primary": QColor(40, 45, 60),
            "text_secondary": QColor(100, 105, 120),
            "cpu_color": QColor(220, 60, 80),
            "mem_color": QColor(40, 150, 150),
            "net_color": QColor(40, 120, 200),
            "warning_color": QColor(220, 50, 50),
            "grid_color": QColor(180, 185, 200, 80),
        },
        "tech_blue": {
            "name": "科技蓝",
            "bg_start": QColor(10, 25, 50, 230),
            "bg_end": QColor(5, 15, 35, 210),
            "border": QColor(100, 180, 255, 180),
            "text_primary": QColor(200, 230, 255),
            "text_secondary": QColor(130, 170, 210),
            "cpu_color": QColor(255, 107, 107),
            "mem_color": QColor(78, 205, 196),
            "net_color": QColor(69, 185, 255),
            "warning_color": QColor(255, 80, 80),
            "grid_color": QColor(60, 120, 180, 80),
        }
    }
    
    @classmethod
    def get_theme(cls, theme_name):
        """获取指定主题的配色"""
        return cls.THEMES.get(theme_name, cls.THEMES["dark"])


# ======================================
# 硬件监控线程类
# ======================================
class MonitorThread(QThread):
    """硬件监控子线程，负责采集硬件数据
    
    注意：子线程绝对不能操作任何 UI 控件，
    只能通过信号将数据传递给主线程
    """
    
    # 信号定义：将数据发送给主线程
    data_updated = Signal(float, float, float, float)  # cpu, mem, upload, download
    error_occurred = Signal(str)  # 错误信号
    
    def __init__(self, config_manager):
        super().__init__()
        self.config_manager = config_manager
        self.is_running = False
        self._stop_flag = False
        self._is_first_run = True  # 标记是否首次运行
        
        # 网络流量统计相关
        self._prev_net_io = None
        self._prev_time = None
        
        # 获取初始网络接口状态
        try:
            self._prev_net_io = psutil.net_io_counters()
            self._prev_time = time.time()
        except Exception as e:
            pass
    
    def run(self):
        """线程主循环"""
        self.is_running = True
        self._stop_flag = False
        self._is_first_run = True
        
        # 首次运行时进行一次 CPU 采样（阻塞模式）
        if self._is_first_run:
            try:
                psutil.cpu_percent(interval=0.5)
                self._is_first_run = False
            except Exception:
                pass
        
        while not self._stop_flag:
            try:
                # 获取配置的刷新频率
                refresh_rate = self.config_manager.get("refresh_rate", 1.0)
                
                # 采集数据
                cpu_percent = self._get_cpu_usage()
                mem_percent = self._get_memory_usage()
                upload_speed, download_speed = self._get_network_speed()
                
                # 通过信号发送数据给主线程
                self.data_updated.emit(cpu_percent, mem_percent, upload_speed, download_speed)
                
                # 按照刷新频率休眠（使用分段休眠，以便快速响应停止请求）
                sleep_interval = 0.1
                total_slept = 0
                while total_slept < refresh_rate and not self._stop_flag:
                    time.sleep(sleep_interval)
                    total_slept += sleep_interval
                    
            except Exception as e:
                # 捕获所有异常，避免线程崩溃
                try:
                    self.error_occurred.emit(f"监控异常: {str(e)}")
                except Exception:
                    pass
                # 即使出错也继续运行
                time.sleep(1.0)
        
        self.is_running = False
    
    def stop(self):
        """停止线程"""
        self._stop_flag = True
    
    def _get_cpu_usage(self):
        """获取 CPU 使用率"""
        try:
            return float(psutil.cpu_percent(interval=None))
        except Exception:
            return 0.0
    
    def _get_memory_usage(self):
        """获取内存使用率"""
        try:
            mem = psutil.virtual_memory()
            return float(mem.percent)
        except Exception:
            return 0.0
    
    def _get_network_speed(self):
        """
        计算网络上传/下载速度
        返回值单位：MB/s
        """
        try:
            current_net_io = psutil.net_io_counters()
            current_time = time.time()
            
            if self._prev_net_io is None or self._prev_time is None:
                self._prev_net_io = current_net_io
                self._prev_time = current_time
                return 0.0, 0.0
            
            # 计算时间差
            time_diff = current_time - self._prev_time
            if time_diff <= 0:
                time_diff = 1.0
            
            # 计算字节差（注意：psutil 的 sent 是上传，recv 是下载）
            bytes_sent = current_net_io.bytes_sent - self._prev_net_io.bytes_sent
            bytes_recv = current_net_io.bytes_recv - self._prev_net_io.bytes_recv
            
            # 防止出现负数（可能是网络接口重置）
            if bytes_sent < 0:
                bytes_sent = 0
            if bytes_recv < 0:
                bytes_recv = 0
            
            # 转换为 MB/s
            upload_speed = (bytes_sent / time_diff) / (1024 * 1024)
            download_speed = (bytes_recv / time_diff) / (1024 * 1024)
            
            # 保存当前状态供下次计算
            self._prev_net_io = current_net_io
            self._prev_time = current_time
            
            return round(upload_speed, 3), round(download_speed, 3)
            
        except Exception:
            return 0.0, 0.0


# ======================================
# 动态折线图组件
# ======================================
class DynamicChart(QWidget):
    """动态折线图组件，实时绘制最近30秒的数据"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        
        # 数据缓冲区，存储最近 30 秒的数据点
        self.max_points = 30  # 最多保存30个点（假设1秒刷新一次，就是30秒）
        self.cpu_data = [0.0] * self.max_points
        self.mem_data = [0.0] * self.max_points
        self.net_data = [0.0] * self.max_points
        
        # 主题配色
        self.theme = ThemeColors.get_theme("dark")
        
        # 设置属性
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMinimumHeight(100)
    
    def set_theme(self, theme_name):
        """设置主题"""
        self.theme = ThemeColors.get_theme(theme_name)
        self.update()
    
    def update_data(self, cpu, mem, net_down):
        """更新数据并刷新图表"""
        # 添加新数据
        self.cpu_data.append(float(cpu))
        self.mem_data.append(float(mem))
        # 网速曲线需要归一化处理，取最近最大值的比例
        self.net_data.append(float(net_down))
        
        # 保持数据长度
        if len(self.cpu_data) > self.max_points:
            self.cpu_data.pop(0)
            self.mem_data.pop(0)
            self.net_data.pop(0)
        
        # 触发重绘
        self.update()
    
    def paintEvent(self, event):
        """绘制图表"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        
        rect = self.rect()
        padding = 10
        chart_rect = rect.adjusted(padding, padding, -padding, -padding)
        
        if chart_rect.width() <= 1 or chart_rect.height() <= 1:
            return
        
        # 绘制网格
        self._draw_grid(painter, chart_rect)
        
        # 绘制曲线
        self._draw_curves(painter, chart_rect)
    
    def _draw_grid(self, painter, rect):
        """绘制网格线"""
        grid_color = self.theme["grid_color"]
        pen = QPen(grid_color)
        pen.setStyle(Qt.DashLine)
        pen.setWidth(1)
        painter.setPen(pen)
        
        # 水平网格线
        lines_count = 4
        for i in range(lines_count + 1):
            y = rect.top() + (rect.height() * i / lines_count)
            painter.drawLine(
                int(rect.left()), int(y),
                int(rect.right()), int(y)
            )
    
    def _draw_curves(self, painter, rect):
        """绘制三条数据曲线"""
        if len(self.cpu_data) < 2:
            return
        
        width = rect.width()
        height = rect.height()
        point_count = len(self.cpu_data)
        
        # 计算网络数据的最大值用于归一化
        max_net = max(max(self.net_data), 0.1)
        
        # 绘制三条曲线
        curves = [
            (self.cpu_data, 100.0, self.theme["cpu_color"]),
            (self.mem_data, 100.0, self.theme["mem_color"]),
            (self.net_data, max_net, self.theme["net_color"]),
        ]
        
        for data, max_val, color in curves:
            # 绘制填充区域
            self._draw_area(painter, rect, data, max_val, color)
            
            # 绘制曲线
            self._draw_line(painter, rect, data, max_val, color)
    
    def _draw_line(self, painter, rect, data, max_val, color):
        """绘制折线"""
        pen = QPen(color)
        pen.setWidth(2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        
        path = QPainterPath()
        width = rect.width()
        height = rect.height()
        point_count = len(data)
        
        for i in range(point_count):
            x = rect.left() + (width * i / (point_count - 1)) if point_count > 1 else rect.center().x()
            # 归一化并反转Y轴（坐标系原点在左上角）
            normalized_val = min(max(data[i] / max_val, 0), 1)
            y = rect.bottom() - (height * normalized_val)
            
            if i == 0:
                path.moveTo(int(x), int(y))
            else:
                # 使用贝塞尔曲线平滑连接
                if i > 0:
                    prev_x = rect.left() + (width * (i-1) / (point_count - 1))
                    prev_y = rect.bottom() - (height * min(max(data[i-1] / max_val, 0), 1))
                    cx = (prev_x + x) / 2
                    path.quadTo(int(prev_x), int(prev_y), int(cx), int((prev_y + y) / 2))
        
        # 最后一个点
        if point_count > 0:
            last_i = point_count - 1
            last_x = rect.left() + (width * last_i / (point_count - 1)) if point_count > 1 else rect.center().x()
            last_normalized = min(max(data[last_i] / max_val, 0), 1)
            last_y = rect.bottom() - (height * last_normalized)
            path.lineTo(int(last_x), int(last_y))
        
        painter.drawPath(path)
    
    def _draw_area(self, painter, rect, data, max_val, color):
        """绘制曲线下方的填充区域（带渐变）"""
        if len(data) < 2:
            return
        
        path = QPainterPath()
        width = rect.width()
        height = rect.height()
        point_count = len(data)
        
        # 构建路径
        path.moveTo(int(rect.left()), int(rect.bottom()))
        
        for i in range(point_count):
            x = rect.left() + (width * i / (point_count - 1)) if point_count > 1 else rect.center().x()
            normalized_val = min(max(data[i] / max_val, 0), 1)
            y = rect.bottom() - (height * normalized_val)
            
            if i == 0:
                path.lineTo(int(x), int(y))
            else:
                prev_x = rect.left() + (width * (i-1) / (point_count - 1))
                prev_y = rect.bottom() - (height * min(max(data[i-1] / max_val, 0), 1))
                cx = (prev_x + x) / 2
                path.quadTo(int(prev_x), int(prev_y), int(cx), int((prev_y + y) / 2))
        
        last_i = point_count - 1
        last_x = rect.left() + (width * last_i / (point_count - 1)) if point_count > 1 else rect.center().x()
        last_normalized = min(max(data[last_i] / max_val, 0), 1)
        last_y = rect.bottom() - (height * last_normalized)
        path.lineTo(int(last_x), int(last_y))
        path.lineTo(int(rect.right()), int(rect.bottom()))
        path.closeSubpath()
        
        # 创建渐变填充
        gradient = QLinearGradient(0, rect.top(), 0, rect.bottom())
        fill_color = QColor(color)
        fill_color.setAlpha(40)
        gradient.setColorAt(0, fill_color)
        bottom_color = QColor(color)
        bottom_color.setAlpha(5)
        gradient.setColorAt(1, bottom_color)
        
        painter.setBrush(gradient)
        painter.setPen(Qt.NoPen)
        painter.drawPath(path)


# ======================================
# 数据显示卡片组件
# ======================================
class DataCard(QWidget):
    """数据显示卡片组件"""
    
    def __init__(self, label_text, color, warning_threshold=None, parent=None):
        super().__init__(parent)
        self.label_text = label_text
        self.color = color
        self.warning_threshold = warning_threshold
        self.current_value = 0.0
        self.is_warning = False
        self.theme = ThemeColors.get_theme("dark")
        self.unit = "%"  # 初始化默认单位
        
        # 设置属性和大小
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMinimumHeight(55)
        self.setMinimumWidth(120)
    
    def set_theme(self, theme_name):
        """设置主题"""
        self.theme = ThemeColors.get_theme(theme_name)
        self.update()
    
    def set_value(self, value, unit="%"):
        """设置显示值"""
        self.current_value = value
        self.unit = unit
        
        # 检查是否超过阈值
        if self.warning_threshold is not None:
            self.is_warning = value > self.warning_threshold
        
        self.update()
    
    def paintEvent(self, event):
        """绘制卡片"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        
        rect = self.rect()
        width = rect.width()
        height = rect.height()
        
        # 决定颜色
        if self.is_warning:
            display_color = self.theme["warning_color"]
        else:
            display_color = self.color
        
        # 绘制背景圆角矩形
        bg_color = QColor(self.theme["bg_start"])
        bg_color.setAlpha(40)
        painter.setBrush(bg_color)
        painter.setPen(Qt.NoPen)
        radius = 8
        painter.drawRoundedRect(rect, radius, radius)
        
        # 绘制左侧颜色条
        bar_rect = QRect(2, 6, 4, height - 12)
        painter.setBrush(display_color)
        painter.drawRoundedRect(bar_rect, 2, 2)
        
        # 绘制标签文字
        painter.setPen(self.theme["text_primary"])
        label_font = QFont("Microsoft YaHei", 9)
        painter.setFont(label_font)
        
        # 标签位置：左侧颜色条右边，顶部
        label_rect = QRect(14, 6, width - 18, 20)
        painter.drawText(label_rect, Qt.AlignLeft | Qt.AlignVCenter, self.label_text)
        
        # 绘制数值文字
        value_font = QFont("Microsoft YaHei", 12, QFont.Bold)
        painter.setFont(value_font)
        painter.setPen(display_color)
        
        # 格式化数值
        if hasattr(self, 'unit'):
            if self.unit == "%":
                value_text = f"{self.current_value:.1f}%"
            elif self.unit == "MB/s":
                value_text = f"{self.current_value:.2f} MB/s"
            else:
                value_text = f"{self.current_value:.1f}"
        else:
            value_text = f"{self.current_value:.1f}%"
        
        # 数值位置：标签下方
        value_rect = QRect(14, 26, width - 18, height - 30)
        painter.drawText(value_rect, Qt.AlignLeft | Qt.AlignVCenter, value_text)


# ======================================
# 主悬浮窗口
# ======================================
class FloatingMonitor(QWidget):
    """主悬浮监控窗口"""
    
    def __init__(self, config_manager):
        super().__init__()
        
        self.config_manager = config_manager
        self.theme_name = self.config_manager.get("theme", "dark")
        self.theme = ThemeColors.get_theme(self.theme_name)
        
        # 窗口属性
        self.setWindowFlags(
            Qt.FramelessWindowHint |          # 无边框
            Qt.WindowStaysOnTopHint |         # 窗口置顶
            Qt.Tool |                         # 不在任务栏显示
            Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        
        # 窗口固定大小
        self.setFixedSize(280, 320)
        
        # 拖拽相关
        self.dragging = False
        self.drag_position = QPoint()
        
        # 贴边吸附相关
        self.snap_threshold = 15  # 吸附阈值（像素）
        
        # 初始化数据
        self.cpu_value = 0.0
        self.mem_value = 0.0
        self.upload_speed = 0.0
        self.download_speed = 0.0
        
        # 数据缓冲区（用于图表）
        self.max_data_points = 30
        self.cpu_history = [0.0] * self.max_data_points
        self.mem_history = [0.0] * self.max_data_points
        self.net_history = [0.0] * self.max_data_points
        
        # 初始化 UI
        self._init_ui()
        
        # 初始化监控线程
        self.monitor_thread = MonitorThread(self.config_manager)
        self.monitor_thread.data_updated.connect(self._on_data_updated)
        self.monitor_thread.error_occurred.connect(self._on_monitor_error)
        self.monitor_thread.start()
        
        # 恢复窗口位置
        self._restore_window_position()
        
        # 初始化系统托盘
        self._init_tray()
        
        # 显示窗口
        self.show()
    
    def _init_ui(self):
        """初始化 UI 布局"""
        # 主布局
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)
        
        # 标题栏
        title_layout = QHBoxLayout()
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(5)
        
        # 标题标签
        self.title_label = QLabel("硬件监控")
        self.title_label.setStyleSheet("""
            QLabel {
                color: white;
                font-size: 13px;
                font-weight: bold;
                font-family: "Microsoft YaHei";
                background: transparent;
            }
        """)
        title_layout.addWidget(self.title_label)
        title_layout.addStretch()
        
        # 时间标签
        self.time_label = QLabel("")
        self.time_label.setStyleSheet("""
            QLabel {
                color: #9095A0;
                font-size: 10px;
                font-family: "Microsoft YaHei";
                background: transparent;
            }
        """)
        title_layout.addWidget(self.time_label)
        
        main_layout.addLayout(title_layout)
        
        # 数据卡片布局（上排：CPU 和 内存）
        cards_layout1 = QHBoxLayout()
        cards_layout1.setSpacing(8)
        
        self.cpu_card = DataCard("CPU 占用", self.theme["cpu_color"], warning_threshold=80)
        self.cpu_card.set_theme(self.theme_name)
        cards_layout1.addWidget(self.cpu_card, 1)
        
        self.mem_card = DataCard("内存占用", self.theme["mem_color"], warning_threshold=85)
        self.mem_card.set_theme(self.theme_name)
        cards_layout1.addWidget(self.mem_card, 1)
        
        main_layout.addLayout(cards_layout1)
        
        # 数据卡片布局（下排：上传和下载）
        cards_layout2 = QHBoxLayout()
        cards_layout2.setSpacing(8)
        
        self.upload_card = DataCard("上传速度", self.theme["net_color"])
        self.upload_card.set_theme(self.theme_name)
        cards_layout2.addWidget(self.upload_card, 1)
        
        self.download_card = DataCard("下载速度", self.theme["net_color"])
        self.download_card.set_theme(self.theme_name)
        cards_layout2.addWidget(self.download_card, 1)
        
        main_layout.addLayout(cards_layout2)
        
        # 图表
        self.chart = DynamicChart(self)
        self.chart.set_theme(self.theme_name)
        main_layout.addWidget(self.chart, 1)
        
        # 定时器更新时间
        self.time_timer = QTimer(self)
        self.time_timer.timeout.connect(self._update_time)
        self.time_timer.start(1000)
        self._update_time()
    
    def _init_tray(self):
        """初始化系统托盘"""
        # 检查系统是否支持托盘
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon = None
            return
        
        self.tray_icon = QSystemTrayIcon(self)
        
        # 使用系统默认图标（或者创建一个简单的图标）
        icon = self.style().standardIcon(QStyle.SP_ComputerIcon)
        self.tray_icon.setIcon(icon)
        self.tray_icon.setToolTip("硬件监控工具")
        
        # 创建托盘菜单
        self.tray_menu = QMenu(self)
        
        # 显示/隐藏窗口
        self.toggle_action = QAction("显示窗口", self)
        self.toggle_action.triggered.connect(self._toggle_window)
        self.tray_menu.addAction(self.toggle_action)
        
        self.tray_menu.addSeparator()
        
        # 刷新频率子菜单
        refresh_menu = self.tray_menu.addMenu("刷新频率")
        refresh_group = QActionGroup(self)
        
        for rate, label in [(0.5, "0.5 秒"), (1.0, "1 秒"), (2.0, "2 秒")]:
            action = QAction(label, self)
            action.setCheckable(True)
            action.setData(rate)
            action.triggered.connect(lambda checked, r=rate: self._set_refresh_rate(r))
            refresh_group.addAction(action)
            refresh_menu.addAction(action)
            
            # 选中当前配置
            if abs(self.config_manager.get("refresh_rate", 1.0) - rate) < 0.01:
                action.setChecked(True)
        
        # 主题切换子菜单
        theme_menu = self.tray_menu.addMenu("皮肤切换")
        theme_group = QActionGroup(self)
        
        for theme_key in ["dark", "light", "tech_blue"]:
            theme_info = ThemeColors.get_theme(theme_key)
            action = QAction(theme_info["name"], self)
            action.setCheckable(True)
            action.setData(theme_key)
            action.triggered.connect(lambda checked, t=theme_key: self._set_theme(t))
            theme_group.addAction(action)
            theme_menu.addAction(action)
            
            if self.theme_name == theme_key:
                action.setChecked(True)
        
        # 开机自启动
        self.auto_start_action = QAction("开机自动启动", self)
        self.auto_start_action.setCheckable(True)
        self.auto_start_action.setChecked(self.config_manager.get("auto_start", False))
        self.auto_start_action.triggered.connect(self._toggle_auto_start)
        self.tray_menu.addAction(self.auto_start_action)
        
        self.tray_menu.addSeparator()
        
        # 隐藏到托盘
        hide_action = QAction("隐藏到托盘", self)
        hide_action.triggered.connect(self.hide)
        self.tray_menu.addAction(hide_action)
        
        # 完全退出
        quit_action = QAction("完全退出", self)
        quit_action.triggered.connect(self._quit_application)
        self.tray_menu.addAction(quit_action)
        
        self.tray_icon.setContextMenu(self.tray_menu)
        
        # 双击托盘显示/隐藏窗口
        self.tray_icon.activated.connect(self._on_tray_activated)
        
        self.tray_icon.show()
    
    def _on_tray_activated(self, reason):
        """托盘图标激活事件"""
        if reason == QSystemTrayIcon.DoubleClick:
            self._toggle_window()
        elif reason == QSystemTrayIcon.Trigger:
            # 单击也显示菜单，但保持简洁
            pass
    
    def _toggle_window(self):
        """切换窗口显示/隐藏"""
        if self.isVisible():
            self.hide()
            self.toggle_action.setText("显示窗口")
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            self.toggle_action.setText("隐藏窗口")
    
    def _set_refresh_rate(self, rate):
        """设置刷新频率"""
        self.config_manager.set("refresh_rate", rate)
    
    def _set_theme(self, theme_name):
        """设置主题"""
        self.theme_name = theme_name
        self.theme = ThemeColors.get_theme(theme_name)
        self.config_manager.set("theme", theme_name)
        
        # 更新所有组件的主题
        self.cpu_card.set_theme(theme_name)
        self.mem_card.set_theme(theme_name)
        self.upload_card.set_theme(theme_name)
        self.download_card.set_theme(theme_name)
        self.chart.set_theme(theme_name)
        
        # 更新标题颜色
        self._update_title_style()
        
        self.update()
    
    def _update_title_style(self):
        """更新标题样式"""
        text_color = self.theme["text_primary"]
        secondary_color = self.theme["text_secondary"]
        
        self.title_label.setStyleSheet(f"""
            QLabel {{
                color: {text_color.name()};
                font-size: 13px;
                font-weight: bold;
                font-family: "Microsoft YaHei";
                background: transparent;
            }}
        """)
        
        self.time_label.setStyleSheet(f"""
            QLabel {{
                color: {secondary_color.name()};
                font-size: 10px;
                font-family: "Microsoft YaHei";
                background: transparent;
            }}
        """)
    
    def _toggle_auto_start(self):
        """切换开机自启动"""
        try:
            is_enabled = self.auto_start_action.isChecked()
            self.config_manager.set("auto_start", is_enabled)
            
            # 写入/删除注册表
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
            app_name = "HardwareMonitor"
            app_path = f'"{sys.executable}" "{os.path.abspath(__file__)}"'
            
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                key_path,
                0,
                winreg.KEY_SET_VALUE | winreg.KEY_READ
            )
            
            if is_enabled:
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, app_path)
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
            
            winreg.CloseKey(key)
            
        except Exception as e:
            print(f"设置开机自启动失败: {e}")
    
    def _update_time(self):
        """更新时间显示"""
        current_time = datetime.now().strftime("%H:%M:%S")
        self.time_label.setText(current_time)
    
    def _save_window_position(self):
        """保存窗口位置"""
        pos = self.pos()
        self.config_manager.set("window_pos", [pos.x(), pos.y()])
    
    def _restore_window_position(self):
        """恢复窗口位置"""
        pos_data = self.config_manager.get("window_pos")
        if pos_data and isinstance(pos_data, list) and len(pos_data) == 2:
            self.move(pos_data[0], pos_data[1])
        else:
            # 默认显示在屏幕右上角
            screen = QApplication.primaryScreen().availableGeometry()
            x = screen.right() - self.width() - 20
            y = screen.top() + 20
            self.move(x, y)
    
    def _on_data_updated(self, cpu, mem, upload, download):
        """
        接收监控线程的数据更新
        注意：此函数在主线程执行，可以安全操作 UI
        """
        try:
            self.cpu_value = cpu
            self.mem_value = mem
            self.upload_speed = upload
            self.download_speed = download
            
            # 更新卡片显示
            self.cpu_card.set_value(cpu, "%")
            self.mem_card.set_value(mem, "%")
            self.upload_card.set_value(upload, "MB/s")
            self.download_card.set_value(download, "MB/s")
            
            # 更新图表数据
            self.chart.update_data(cpu, mem, download)
            
        except Exception as e:
            print(f"数据更新异常: {e}")
    
    def _on_monitor_error(self, error_msg):
        """接收监控线程的错误信息"""
        print(f"监控错误: {error_msg}")
    
    def _quit_application(self):
        """完全退出应用程序"""
        # 保存窗口位置
        self._save_window_position()
        
        # 停止监控线程
        if hasattr(self, 'monitor_thread') and self.monitor_thread.isRunning():
            self.monitor_thread.stop()
            self.monitor_thread.wait(3000)  # 等待最多3秒
        
        # 隐藏托盘图标
        if hasattr(self, 'tray_icon') and self.tray_icon:
            self.tray_icon.hide()
        
        # 退出应用
        QApplication.quit()
    
    # ======================================
    # 窗口事件处理
    # ======================================
    
    def paintEvent(self, event):
        """绘制窗口背景"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        
        rect = self.rect()
        
        # 创建圆角路径
        path = QPainterPath()
        radius = 12
        path.addRoundedRect(rect, radius, radius)
        
        # 绘制渐变背景
        gradient = QLinearGradient(0, 0, 0, rect.height())
        gradient.setColorAt(0, self.theme["bg_start"])
        gradient.setColorAt(1, self.theme["bg_end"])
        
        painter.setBrush(gradient)
        painter.setPen(QPen(self.theme["border"], 1))
        painter.drawPath(path)
    
    def mousePressEvent(self, event):
        """鼠标按下事件（开始拖拽）"""
        if event.button() == Qt.LeftButton:
            self.dragging = True
            self.drag_position = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
    
    def mouseMoveEvent(self, event):
        """鼠标移动事件（拖拽窗口）"""
        if self.dragging and event.buttons() & Qt.LeftButton:
            new_pos = event.globalPosition().toPoint() - self.drag_position
            self.move(new_pos)
            event.accept()
    
    def mouseReleaseEvent(self, event):
        """鼠标释放事件（结束拖拽，执行贴边吸附）"""
        if event.button() == Qt.LeftButton and self.dragging:
            self.dragging = False
            self._perform_snap()
            self._save_window_position()
            event.accept()
    
    def _perform_snap(self):
        """执行贴边吸附"""
        try:
            screen = QApplication.primaryScreen().availableGeometry()
            window_rect = self.frameGeometry()
            
            snap_threshold = self.snap_threshold
            new_x = window_rect.x()
            new_y = window_rect.y()
            
            # 贴左边
            if window_rect.left() - screen.left() < snap_threshold:
                new_x = screen.left()
            
            # 贴右边
            if screen.right() - window_rect.right() < snap_threshold:
                new_x = screen.right() - window_rect.width()
            
            # 贴顶部
            if window_rect.top() - screen.top() < snap_threshold:
                new_y = screen.top()
            
            # 移动到吸附位置
            if new_x != window_rect.x() or new_y != window_rect.y():
                self.move(new_x, new_y)
                
        except Exception as e:
            print(f"贴边吸附异常: {e}")
    
    def contextMenuEvent(self, event):
        """右键菜单事件"""
        if hasattr(self, 'tray_menu') and self.tray_menu:
            self.tray_menu.exec(event.globalPos())
    
    def closeEvent(self, event):
        """窗口关闭事件（最小化到托盘）"""
        event.ignore()
        self.hide()
        if hasattr(self, 'toggle_action'):
            self.toggle_action.setText("显示窗口")


# ======================================
# 主程序入口
# ======================================
def main():
    """主程序入口"""
    try:
        # 启用高 DPI 支持
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        
        # 创建应用
        app = QApplication(sys.argv)
        
        # 设置应用信息
        app.setApplicationName("硬件监控工具")
        app.setApplicationVersion("1.0.0")
        
        # 设置为不退出（当窗口关闭时）
        app.setQuitOnLastWindowClosed(False)
        
        # 初始化配置管理器
        config_manager = ConfigManager()
        
        # 创建主窗口
        window = FloatingMonitor(config_manager)
        
        # 运行事件循环
        sys.exit(app.exec())
        
    except Exception as e:
        print(f"程序启动错误: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
#Pydroid run kivy
"""函数图像生成器（Kivy 手机版）

在手机上运行：
  1. 安装 Pydroid 3（应用商店 / Google Play 搜 "Pydroid 3"）
  2. Pydroid 3 菜单 -> Pip -> 安装 kivy
  3. 打开本文件，点右上角运行按钮
"""

import ast
import json
import math
import os
import struct
import wave

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.graphics import Color, Line, Rectangle
from kivy.metrics import dp
from kivy.properties import ListProperty, NumericProperty, BooleanProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.checkbox import CheckBox
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.core.audio import SoundLoader

COLORS = ["#e45756", "#4c78a8", "#f58518", "#54a24b",
          "#b279a2", "#72b7b2", "#2b5b84", "#d4a6a6",
          "#e5c07b", "#1a3f5c", "#8a8f98", "#222222"]

# 注册中文字体：优先用打包进 APK 的思源黑体，其次用系统字体兜底。
# 同时覆盖 Kivy 默认的 Arial / Default，让所有 Label/Button/TextInput 都显示中文。
FONT_NAME = "ChineseFont"
_font_candidates = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "NotoSansSC-Regular.ttf"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "NotoSansCJKsc-Regular.otf"),
    "/system/fonts/NotoSansCJK-Regular.ttc",
    "/system/fonts/NotoSansCJKsc-Regular.otf",
    "/system/fonts/DroidSansFallback.ttf",
]
_cjk_font = None
for _path in _font_candidates:
    if os.path.exists(_path):
        _cjk_font = _path
        break

if _cjk_font:
    for _name in ("ChineseFont", "Arial", "Default"):
        try:
            LabelBase.register(name=_name, fn_regular=_cjk_font)
        except Exception:
            pass


# ---------------- 表达式解析 ----------------

def normalize(text):
    text = text.replace("π", "pi").replace("×", "*").replace("÷", "/")
    text = text.replace("−", "-").replace("^", "**")
    return text.strip()


def to_color(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


class SafeEvaluator:
    FUNCS = {
        "sin": math.sin, "cos": math.cos, "tan": math.tan,
        "asin": math.asin, "acos": math.acos, "atan": math.atan,
        "sqrt": math.sqrt, "abs": abs, "log": math.log,
        "log10": math.log10, "exp": math.exp,
        "floor": math.floor, "ceil": math.ceil, "round": round,
    }
    CONSTS = {"pi": math.pi, "e": math.e}
    OPS = {
        ast.Add: lambda a, b: a + b,
        ast.Sub: lambda a, b: a - b,
        ast.Mult: lambda a, b: a * b,
        ast.Div: lambda a, b: a / b,
        ast.Pow: lambda a, b: a ** b,
        ast.Mod: lambda a, b: a % b,
    }

    @staticmethod
    def parse(expr):
        if not expr.strip():
            raise ValueError("函数表达式不能为空。")
        tree = ast.parse(normalize(expr), mode="eval")
        SafeEvaluator.check(tree.body)
        return tree.body

    @staticmethod
    def check(node):
        if isinstance(node, (ast.Constant, ast.Name)):
            if isinstance(node, ast.Name) and node.id not in ("x",) and node.id not in SafeEvaluator.CONSTS:
                raise ValueError("不支持的符号：" + node.id)
            return
        if isinstance(node, ast.BinOp) and type(node.op) in SafeEvaluator.OPS:
            SafeEvaluator.check(node.left)
            SafeEvaluator.check(node.right)
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            SafeEvaluator.check(node.operand)
            return
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in SafeEvaluator.FUNCS:
                raise ValueError("不支持的函数调用。")
            for arg in node.args:
                SafeEvaluator.check(arg)
            if node.keywords:
                raise ValueError("不支持关键字参数。")
            return
        raise ValueError("表达式中含有不支持的语法。")

    @staticmethod
    def value(node, x):
        if isinstance(node, ast.Constant):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id == "x":
                return x
            return SafeEvaluator.CONSTS[node.id]
        if isinstance(node, ast.BinOp):
            a = SafeEvaluator.value(node.left, x)
            b = SafeEvaluator.value(node.right, x)
            return SafeEvaluator.OPS[type(node.op)](a, b)
        if isinstance(node, ast.UnaryOp):
            v = SafeEvaluator.value(node.operand, x)
            return v if isinstance(node.op, ast.UAdd) else -v
        if isinstance(node, ast.Call):
            args = [SafeEvaluator.value(a, x) for a in node.args]
            return SafeEvaluator.FUNCS[node.func.id](*args)
        raise ValueError("无法计算该表达式。")


# ---------------- 绘图区域 ----------------

class PlotCanvas(Widget):
    funcs = ListProperty([])
    xmin = NumericProperty(-10.0)
    xmax = NumericProperty(10.0)
    ymin = NumericProperty(-6.0)
    ymax = NumericProperty(6.0)
    samples = NumericProperty(600)
    show_grid = BooleanProperty(True)
    show_axes = BooleanProperty(True)
    show_legend = BooleanProperty(True)
    equal_aspect = BooleanProperty(False)
    scan_x = NumericProperty(-1e18)

    def __init__(self, **kwargs):
        super(PlotCanvas, self).__init__(**kwargs)
        self._touches = []
        self._last = None
        self._pinch = None
        self.bind(funcs=self._changed, xmin=self._changed, xmax=self._changed,
                  ymin=self._changed, ymax=self._changed, samples=self._changed,
                  show_grid=self._changed, show_axes=self._changed,
                  show_legend=self._changed, equal_aspect=self._changed,
                  scan_x=self._changed, size=self._changed, pos=self._changed)

    def _changed(self, *args):
        self.redraw()

    def to_px(self, x, y):
        w, h = self.width, self.height
        return ((x - self.xmin) / (self.xmax - self.xmin) * w,
                (y - self.ymin) / (self.ymax - self.ymin) * h)

    def to_data(self, px, py):
        return (self.xmin + px / self.width * (self.xmax - self.xmin),
                self.ymin + py / self.height * (self.ymax - self.ymin))

    def redraw(self):
        self.canvas.clear()
        if self.width <= 2 or self.height <= 2:
            return
        with self.canvas:
            Color(1, 1, 1, 1)
            Rectangle(pos=self.pos, size=self.size)

            if self.show_grid:
                Color(0.88, 0.91, 0.94, 1)
                for i in range(1, 11):
                    x = self.xmin + (self.xmax - self.xmin) * i / 10.0
                    px, _ = self.to_px(x, 0)
                    Line(points=[self.x + px, self.y, self.x + px, self.y + self.height], width=1)
                    y = self.ymin + (self.ymax - self.ymin) * i / 10.0
                    _, py = self.to_px(0, y)
                    Line(points=[self.x, self.y + py, self.x + self.width, self.y + py], width=1)

            if self.show_axes:
                Color(0.45, 0.50, 0.56, 1)
                if self.ymin <= 0 <= self.ymax:
                    _, py = self.to_px(0, 0)
                    Line(points=[self.x, self.y + py, self.x + self.width, self.y + py], width=1.5)
                if self.xmin <= 0 <= self.xmax:
                    px, _ = self.to_px(0, 0)
                    Line(points=[self.x + px, self.y, self.x + px, self.y + self.height], width=1.5)

            for f in self.funcs:
                rgb = to_color(f.get("color", "#e45756"))
                Color(rgb[0], rgb[1], rgb[2], 1)
                n = int(self.samples)
                points = []
                prev_valid = False
                for i in range(n + 1):
                    x = self.xmin + (self.xmax - self.xmin) * i / float(n)
                    try:
                        y = SafeEvaluator.value(f["node"], x)
                        if isinstance(y, complex) or y != y or abs(y) == float("inf"):
                            raise ValueError()
                        y = float(y)
                        if y < self.ymin - 100 * (self.ymax - self.ymin) or y > self.ymax + 100 * (self.ymax - self.ymin):
                            raise ValueError()
                    except Exception:
                        prev_valid = False
                        continue
                    px, py = self.to_px(x, y)
                    if not prev_valid:
                        if len(points) >= 2:
                            Line(points=points, width=2.2)
                        points = []
                    points.extend([self.x + px, self.y + py])
                    prev_valid = True
                if len(points) >= 2:
                    Line(points=points, width=2.2)

            if self.scan_x > -1e17 and self.xmin <= self.scan_x <= self.xmax:
                Color(0.95, 0.55, 0.15, 0.9)
                px, _ = self.to_px(self.scan_x, 0)
                Line(points=[self.x + px, self.y, self.x + px, self.y + self.height],
                     width=2, dash_length=6, dash_offset=4)

            if self.show_legend:
                for i, f in enumerate(self.funcs[:8]):
                    rgb = to_color(f.get("color", "#e45756"))
                    Color(*rgb, 1)
                    y0 = self.y + self.height - dp(20) - i * dp(22)
                    Rectangle(pos=(self.x + dp(8), y0 + dp(6)), size=(dp(16), dp(4)))
                    # 图例文字省略：下方函数列表已用对应颜色标出每条表达式

    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos):
            return False
        if touch.is_mouse_scrolling:
            factor = 0.88 if touch.button == "scrollup" else 1.12
            self.zoom_at(touch.x - self.x, touch.y - self.y, factor)
            return True
        touch.grab(self)
        self._touches.append(touch)
        if len(self._touches) == 1:
            self._last = (touch.x, touch.y)
        elif len(self._touches) == 2:
            a, b = self._touches
            self._pinch = math.hypot(a.x - b.x, a.y - b.y)
        return True

    def on_touch_move(self, touch):
        if touch not in self._touches:
            return False
        if len(self._touches) == 1:
            dx = touch.x - self._last[0]
            dy = touch.y - self._last[1]
            self._last = (touch.x, touch.y)
            wx = dx / self.width * (self.xmax - self.xmin)
            wy = dy / self.height * (self.ymax - self.ymin)
            self.xmin -= wx
            self.xmax -= wx
            self.ymin -= wy
            self.ymax -= wy
        elif len(self._touches) == 2:
            a, b = self._touches
            dist = math.hypot(a.x - b.x, a.y - b.y)
            if self._pinch and dist > 1:
                self.zoom_at((a.x + b.x) / 2 - self.x, (a.y + b.y) / 2 - self.y,
                             self._pinch / dist)
            self._pinch = dist
        return True

    def on_touch_up(self, touch):
        if touch in self._touches:
            self._touches.remove(touch)
            if len(self._touches) == 1:
                self._last = (self._touches[0].x, self._touches[0].y)
                self._pinch = None
            else:
                self._pinch = None
            touch.ungrab(self)
            return True
        return False

    def zoom_at(self, px, py, factor):
        ax, ay = self.to_data(px, py)
        self.xmin = ax - (ax - self.xmin) * factor
        self.xmax = ax + (self.xmax - ax) * factor
        self.ymin = ay - (ay - self.ymin) * factor
        self.ymax = ay + (self.ymax - ay) * factor


# ---------------- 主界面 ----------------

class PlotterApp(App):
    def build(self):
        self.title = "函数图像生成器"
        self.funcs = []
        self.selected = None
        self.new_color = COLORS[0]
        self.focused_input = None
        self.sound = None
        self.scan_event = None
        self.playing = False
        self.saved_file = os.path.join(self.user_data_dir, "保存的函数.json")
        self.sound_file = os.path.join(self.user_data_dir, "sound.wav")

        root = BoxLayout(orientation="vertical", spacing=dp(4), padding=dp(4))

        # 顶部按钮行：竖屏手机宽度有限，两行排列，每行按钮自适应宽度
        top = GridLayout(cols=3, rows=2, size_hint_y=None, height=dp(84), spacing=dp(4))
        for _text, _cb in [("添加", self.add_function), ("修改", self.modify_function),
                           ("删除", self.delete_function), ("清空", self.clear_functions),
                           ("键盘", self.open_keyboard), ("示例", self.open_examples)]:
            top.add_widget(self.mk_btn(_text, _cb))
        root.add_widget(top)

        # 画布放上面，占约 46% 高度，手机上能看清整张图
        self.plot = PlotCanvas(size_hint=(1, 0.46))
        root.add_widget(self.plot)

        # 控制面板放下面，可上下滚动；占剩余高度
        panel = BoxLayout(orientation="vertical", size_hint=(1, 0.54), spacing=dp(4))
        scroll = ScrollView(size_hint=(1, 1))
        inner = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8), padding=dp(4))
        inner.bind(minimum_height=inner.setter("height"))
        scroll.add_widget(inner)
        panel.add_widget(scroll)

        inner.add_widget(Label(text="函数输入", size_hint_y=None, height=dp(24),
                               color=(0.13, 0.22, 0.28, 1), bold=True))
        self.expr_input = self.mk_input("例如 x^2-2")
        inner.add_widget(self.expr_input)

        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(4))
        row.add_widget(self.mk_btn("颜色", self.open_color_picker))
        row.add_widget(Widget())
        inner.add_widget(row)

        inner.add_widget(Label(text="函数列表（点击选中）", size_hint_y=None, height=dp(24),
                               color=(0.13, 0.22, 0.28, 1), bold=True))
        self.list_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(2))
        self.list_box.bind(minimum_height=self.list_box.setter("height"))
        list_scroll = ScrollView(size_hint_y=None, height=dp(140))
        list_scroll.add_widget(self.list_box)
        inner.add_widget(list_scroll)

        inner.add_widget(Label(text="坐标范围", size_hint_y=None, height=dp(24),
                               color=(0.13, 0.22, 0.28, 1), bold=True))
        grid = GridLayout(cols=2, size_hint_y=None, height=dp(108), spacing=dp(4))
        self.range_inputs = []
        for hint, val in [("x 最小", "-10"), ("x 最大", "10"),
                          ("y 最小", "-6"), ("y 最大", "6")]:
            inp = self.mk_input(hint, val)
            self.range_inputs.append(inp)
            grid.add_widget(inp)
        inner.add_widget(grid)

        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(4))
        row.add_widget(self.mk_btn("应用范围", self.apply_range))
        row.add_widget(self.mk_btn("自动 Y 范围", self.auto_y_range))
        inner.add_widget(row)

        inner.add_widget(Label(text="显示选项", size_hint_y=None, height=dp(24),
                               color=(0.13, 0.22, 0.28, 1), bold=True))
        opts = GridLayout(cols=2, size_hint_y=None, height=dp(90), spacing=dp(2))
        initial = {"show_grid": True, "show_axes": True,
                   "show_legend": True, "equal_aspect": False}
        for text, attr in [("网格", "show_grid"), ("坐标轴", "show_axes"),
                           ("图例", "show_legend"), ("等比例", "equal_aspect")]:
            cb = CheckBox(size_hint_x=None, width=dp(36))
            cb.active = initial[attr]
            cb.bind(active=lambda inst, v, a=attr: setattr(self.plot, a, v))
            opts.add_widget(cb)
            opts.add_widget(Label(text=text, size_hint_y=None, height=dp(30)))
        inner.add_widget(opts)

        inner.add_widget(Label(text="采样精度", size_hint_y=None, height=dp(24),
                               color=(0.13, 0.22, 0.28, 1), bold=True))
        slider = Slider(min=100, max=3000, value=600, step=100,
                        size_hint_y=None, height=dp(36))
        slider.bind(value=lambda inst, v: setattr(self.plot, "samples", int(v)))
        inner.add_widget(slider)

        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(4))
        row.add_widget(self.mk_btn("保存", self.save_functions))
        row.add_widget(self.mk_btn("导入", self.import_functions))
        inner.add_widget(row)

        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(4))
        row.add_widget(self.mk_btn("播放声音", self.play_sound))
        row.add_widget(self.mk_btn("停止播放", self.stop_sound))
        inner.add_widget(row)

        self.duration = Spinner(text="6 秒", values=("4 秒", "6 秒", "10 秒"),
                                size_hint_y=None, height=dp(36))
        inner.add_widget(self.duration)

        root.add_widget(panel)

        self.status = Label(text="就绪", size_hint_y=None, height=dp(26),
                            color=(0.20, 0.32, 0.40, 1))
        root.add_widget(self.status)

        Window.bind(on_keyboard=self.on_key)
        self.refresh_list()
        return root

    # ---- 小工具 ----

    def mk_btn(self, text, cb):
        return Button(text=text, on_press=lambda _: cb(),
                      size_hint_y=None, height=dp(38),
                      background_color=(0.98, 0.98, 0.99, 1),
                      color=(0.13, 0.20, 0.25, 1), font_size=dp(14))

    def mk_input(self, hint, text=""):
        inp = TextInput(text=text, hint_text=hint, multiline=False,
                        size_hint_y=None, height=dp(38), font_size=dp(15),
                        foreground_color=(0.13, 0.20, 0.25, 1),
                        background_color=(1, 1, 1, 1))
        inp.bind(focus=self.on_focus)
        return inp

    def on_focus(self, inst, focused):
        if focused:
            self.focused_input = inst

    def say(self, text):
        self.status.text = text

    def on_key(self, window, key, scancode, codepoint, modifier):
        if key == 27:
            self.stop_sound()
            return True
        return False

    # ---- 函数列表 ----

    def selected_index(self):
        return self.selected

    def refresh_list(self):
        self.list_box.clear_widgets()
        if not self.funcs:
            self.list_box.add_widget(Label(text="（暂无函数）", size_hint_y=None,
                                           height=dp(30), color=(0.5, 0.5, 0.5, 1)))
        for i, f in enumerate(self.funcs):
            rgb = to_color(f["color"])
            btn = Button(text="y = " + f["expr"], size_hint_y=None, height=dp(34),
                         background_color=(rgb[0], rgb[1], rgb[2], 1),
                         color=(1, 1, 1, 1), font_size=dp(13),
                         on_press=lambda _, idx=i: self.select_function(idx))
            self.list_box.add_widget(btn)
        self.plot.funcs = list(self.funcs)

    def select_function(self, idx):
        self.selected = idx
        self.expr_input.text = self.funcs[idx]["expr"]
        self.new_color = self.funcs[idx]["color"]
        self.say("已选中第 %d 条函数" % (idx + 1))

    def add_function(self):
        expr = self.expr_input.text.strip()
        try:
            node = SafeEvaluator.parse(expr)
        except Exception as e:
            self.say("添加失败：" + str(e))
            return
        self.funcs.append({"expr": expr, "color": self.new_color, "node": node})
        self.selected = len(self.funcs) - 1
        self.refresh_list()
        self.say("已添加 y = " + expr)

    def modify_function(self):
        if self.selected is None:
            self.say("请先点击列表中的一条函数。")
            return
        expr = self.expr_input.text.strip()
        try:
            node = SafeEvaluator.parse(expr)
        except Exception as e:
            self.say("修改失败：" + str(e))
            return
        self.funcs[self.selected] = {"expr": expr, "color": self.new_color, "node": node}
        self.refresh_list()
        self.say("已修改为 y = " + expr)

    def delete_function(self):
        if self.selected is None:
            self.say("请先点击列表中的一条函数。")
            return
        self.funcs.pop(self.selected)
        self.selected = None
        self.refresh_list()
        self.say("已删除该函数")

    def clear_functions(self):
        self.funcs = []
        self.selected = None
        self.refresh_list()
        self.say("已清空函数列表")

    # ---- 弹窗 ----

    def popup(self, title, content, size=(dp(330), dp(430))):
        p = Popup(title=title, content=content, size_hint=(None, None), size=size,
                  background_color=(0.96, 0.97, 0.98, 1))
        p.open()
        return p

    def open_keyboard(self):
        layout = GridLayout(cols=5, spacing=dp(4), padding=dp(6))
        keys = [
            "1", "2", "3", "4", "5", "6", "7", "8", "9", "0",
            "+", "-", "*", "/", "^", "(", ")", ".", "π", ",",
            "sin(", "cos(", "tan(", "sqrt(", "abs(",
            "log(", "exp(", "x", "e", "ln(",
            "←", "清空", "关闭",
        ]
        for key in keys:
            btn = Button(text=key, font_size=dp(14),
                         on_press=lambda _, k=key: self.key_press(k))
            layout.add_widget(btn)
        self._kbd = self.popup("屏幕键盘", layout, (dp(360), dp(400)))

    def key_press(self, key):
        target = self.focused_input or self.expr_input
        if key == "关闭":
            self._kbd.dismiss()
            return
        if key == "清空":
            target.text = ""
            return
        if key == "←":
            target.text = target.text[:-1]
            return
        if key == "ln(":
            key = "log("
        pos = target.cursor if target.cursor is not None else len(target.text)
        target.text = target.text[:pos] + key + target.text[pos:]
        target.cursor = pos + len(key)
        target.focus = True

    def open_color_picker(self):
        layout = GridLayout(cols=4, spacing=dp(8), padding=dp(10))
        for c in COLORS:
            btn = Button(background_color=to_color(c) + (1,),
                         on_press=lambda _, color=c: self.pick_color(color))
            layout.add_widget(btn)
        self._color_popup = self.popup("选择曲线颜色", layout, (dp(280), dp(300)))

    def pick_color(self, color):
        self.new_color = color
        if self.selected is not None:
            self.funcs[self.selected]["color"] = color
            self.refresh_list()
            self.say("已修改曲线颜色")
        else:
            self.say("新函数将使用所选颜色")
        self._color_popup.dismiss()

    def open_examples(self):
        layout = BoxLayout(orientation="vertical", spacing=dp(4), padding=dp(8))
        examples = [("一次函数", "2*x+1"), ("二次函数", "x^2-2"),
                    ("反比例", "1/x"), ("正弦", "sin(x)"),
                    ("指数", "exp(x)"), ("绝对值", "abs(x)")]
        for name, expr in examples:
            layout.add_widget(Button(text=name + "：y = " + expr, size_hint_y=None,
                                     height=dp(38),
                                     on_press=lambda _, e=expr: self.fill_example(e)))
        self._example_popup = self.popup("常用示例", layout, (dp(330), dp(360)))

    def fill_example(self, expr):
        self.expr_input.text = expr
        self._example_popup.dismiss()
        self.say("已填入示例，请点击添加")

    # ---- 范围 ----

    def read_range(self):
        try:
            vals = [float(i.text) for i in self.range_inputs]
        except ValueError:
            self.say("坐标范围必须是数字。")
            return False
        if vals[0] >= vals[1] or vals[2] >= vals[3]:
            self.say("范围最小值必须小于最大值。")
            return False
        self.plot.xmin, self.plot.xmax, self.plot.ymin, self.plot.ymax = vals
        return True

    def apply_range(self):
        if self.read_range():
            self.say("坐标范围已应用")

    def auto_y_range(self):
        if not self.funcs:
            self.say("请先添加函数。")
            return
        if not self.read_range():
            return
        low, high = 1e18, -1e18
        for f in self.funcs:
            for i in range(401):
                x = self.plot.xmin + (self.plot.xmax - self.plot.xmin) * i / 400.0
                try:
                    y = float(SafeEvaluator.value(f["node"], x))
                    if y != y or abs(y) == float("inf"):
                        continue
                    low = min(low, y)
                    high = max(high, y)
                except Exception:
                    pass
        if low > high:
            self.say("没有有效的函数值。")
            return
        pad = (high - low) * 0.12 if high > low else 1.0
        self.plot.ymin = low - pad
        self.plot.ymax = high + pad
        self.range_inputs[2].text = "%.3g" % self.plot.ymin
        self.range_inputs[3].text = "%.3g" % self.plot.ymax
        self.say("已自动调整 Y 范围")

    # ---- 保存与导入 ----

    def save_functions(self):
        data = []
        for f in self.funcs:
            data.append({"expr": f["expr"], "color": f["color"]})
        try:
            with open(self.saved_file, "w", encoding="utf-8") as fp:
                json.dump({"range": [self.plot.xmin, self.plot.xmax,
                                     self.plot.ymin, self.plot.ymax],
                           "functions": data}, fp, ensure_ascii=False, indent=2)
            self.say("已保存 %d 条函数" % len(data))
        except Exception as e:
            self.say("保存失败：" + str(e))

    def import_functions(self):
        layout = BoxLayout(orientation="vertical", spacing=dp(4), padding=dp(8))
        try:
            with open(self.saved_file, "r", encoding="utf-8") as fp:
                saved = json.load(fp)
        except Exception:
            saved = None
        if not saved or not saved.get("functions"):
            layout.add_widget(Label(text="暂无保存记录，请先点击保存。",
                                    size_hint_y=None, height=dp(40)))
        else:
            for rec in saved["functions"]:
                layout.add_widget(Button(text="y = " + rec.get("expr", ""),
                                         size_hint_y=None, height=dp(38),
                                         on_press=lambda _, r=rec: self.load_record(r, saved)))
        layout.add_widget(Button(text="关闭", size_hint_y=None, height=dp(38),
                                 on_press=lambda _: self._import_popup.dismiss()))
        self._import_popup = self.popup("导入已保存的函数", layout, (dp(330), dp(400)))

    def load_record(self, rec, saved):
        try:
            node = SafeEvaluator.parse(rec["expr"])
            self.funcs.append({"expr": rec["expr"], "color": rec.get("color", COLORS[0]),
                               "node": node})
            rng = saved.get("range", [])
            if len(rng) == 4:
                self.plot.xmin, self.plot.xmax, self.plot.ymin, self.plot.ymax = rng
                for inp, val in zip(self.range_inputs, rng):
                    inp.text = "%.3g" % val
            self.selected = len(self.funcs) - 1
            self.refresh_list()
            self.say("已导入 y = " + rec["expr"])
            self._import_popup.dismiss()
        except Exception as e:
            self.say("导入失败：" + str(e))

    # ---- 声音播放 ----

    def build_wav(self, idx, seconds):
        f = self.funcs[idx]
        rate = 22050
        count = int(rate * seconds)
        xs = []
        ys = []
        for i in range(count + 1):
            x = self.plot.xmin + (self.plot.xmax - self.plot.xmin) * i / float(count)
            try:
                y = float(SafeEvaluator.value(f["node"], x))
                if y != y or abs(y) == float("inf"):
                    continue
            except Exception:
                continue
            xs.append(x)
            ys.append(y)
        if len(ys) < 10:
            raise ValueError("该函数在所选范围内没有有效数值，无法生成声音。")
        ys.sort()
        lo = ys[int(len(ys) * 0.05)]
        hi = ys[int(len(ys) * 0.95)]
        if hi <= lo:
            lo, hi = ys[0] - 1, ys[-1] + 1
        samples = []
        phase = 0.0
        for i in range(count + 1):
            x = self.plot.xmin + (self.plot.xmax - self.plot.xmin) * i / float(count)
            try:
                y = float(SafeEvaluator.value(f["node"], x))
                if y != y or abs(y) == float("inf"):
                    y = lo
            except Exception:
                y = lo
            t = max(0.0, min(1.0, (y - lo) / (hi - lo)))
            freq = 180.0 * ((1100.0 / 180.0) ** t)
            phase += 2 * math.pi * freq / rate
            fade = min(1.0, i / (rate * 0.05), (count - i) / (rate * 0.05))
            samples.append(int(max(-1.0, min(1.0, math.sin(phase))) * 12000 * fade))
        with wave.open(self.sound_file, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(b"".join(struct.pack("<h", s) for s in samples))
        return xs

    def play_sound(self):
        if self.playing:
            self.say("正在播放中，如需重新播放，请先点击停止播放。")
            return
        if not self.funcs:
            self.say("请先添加至少一个函数，再执行声音播放。")
            return
        idx = self.selected if self.selected is not None else 0
        try:
            seconds = int(self.duration.text.split()[0])
            xs = self.build_wav(idx, seconds)
        except Exception as e:
            self.say(str(e))
            return
        if self.sound is not None:
            self.sound.stop()
        self.sound = SoundLoader.load(self.sound_file)
        if self.sound is None:
            self.say("当前设备不支持声音播放。")
            return
        self.sound.play()
        self.playing = True
        self._scan_xs = xs
        self._scan_i = 0
        self.scan_x = xs[0] if xs else -1e18
        self.say("正在播放 y = %s（%d 秒），图中竖线标示当前扫描位置。" %
                 (self.funcs[idx]["expr"], seconds))
        self.scan_event = Clock.schedule_interval(self.tick_sound, 0.05)

    def tick_sound(self, dt):
        if not self.playing:
            return
        self._scan_i += int(dt * len(self._scan_xs) / max(1, self.duration_seconds()))
        if self._scan_i >= len(self._scan_xs):
            self.stop_sound(finished=True)
            return
        self.scan_x = self._scan_xs[self._scan_i]

    def duration_seconds(self):
        return int(self.duration.text.split()[0])

    def stop_sound(self, finished=False):
        self.playing = False
        if self.scan_event is not None:
            self.scan_event.cancel()
            self.scan_event = None
        if self.sound is not None:
            self.sound.stop()
            self.sound = None
        self.scan_x = -1e18
        if finished:
            self.say("声音播放已结束。")
        elif hasattr(self, "funcs"):
            self.say("声音播放已停止。")


if __name__ == "__main__":
    PlotterApp().run()

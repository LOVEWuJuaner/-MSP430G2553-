"""上下分屏、共享时间轴、浏览历史及手动缩放。"""
from datetime import datetime
import tkinter as tk

YELLOW = "#f4ce68"
CYAN = "#64dce8"
GREEN = "#83dda7"
MUTED = "#a0b7bf"
SCREEN = "#09151c"
GRID = "#233d48"
FONT = "Microsoft YaHei UI"
MONO = "Consolas"
Y_DIVISIONS = 8
# 纵轴用十分之一单位保存，保证各级量程和网格标签都只有一位小数。
Y_STEPS = tuple(step * decade for decade in (1, 10, 100, 1000) for step in (1, 2, 5))


def short(value):
    return f"{value:.4g}"


def local_time(stamp, milliseconds=True):
    value = datetime.fromtimestamp(stamp).strftime("%H:%M:%S.%f")
    return value[:-3] if milliseconds else value[:8]


def y_label(tenths):
    return f"{tenths / 10:.1f}".rstrip("0").rstrip(".")


def y_scale(values, fallback):
    if not values:
        return fallback
    low, high = min(values) * 10, max(values) * 10
    step = next((step for step in Y_STEPS if (Y_DIVISIONS - 2) * step >= high - low), Y_STEPS[-1])
    lower = (round((low + high) / (2 * step)) - Y_DIVISIONS // 2) * step
    return lower, step


class ScopeCanvas(tk.Canvas):
    def __init__(self, master, waveform, manual, view_changed):
        super().__init__(master, background=SCREEN, highlightthickness=0, takefocus=True)
        self.waveform = waveform
        self.manual = manual
        self.view_changed = view_changed
        self.current_mode = None
        self.follow = True
        self.end = None
        self.zoom_span = None
        self.manual_scales = {}
        self.display_scales = {}
        self.panes = {}
        self.x_bounds = (0, 1)
        self.graph_bounds = (64, 164)
        self.drag = None

        self.bind("<Configure>", lambda _event: self.draw())
        self.bind("<ButtonPress-1>", self._drag_start)
        self.bind("<B1-Motion>", self._drag_move)
        self.bind("<ButtonRelease-1>", lambda _event: self._release())
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<Left>", lambda _event: self.move("scroll", -1, "units"))
        self.bind("<Right>", lambda _event: self.move("scroll", 1, "units"))

    def show_latest(self):
        self.follow = True
        self.end = None
        self.draw()

    def set_manual(self):
        if not self.manual():
            self.zoom_span = None
            self.manual_scales.clear()
        self.draw()

    def _release(self):
        self.drag = None

    def _mode_span(self, history):
        mode = self.waveform.selected_mode
        if mode == "single":
            return 6.0
        if mode == "continuous":
            step = (history.period_ms or 3) / 1000
            return step * 64 * 4
        step = (history.period_ms or (0.1 if mode == "voltage" else 50)) / 1000
        return step * 160 * 1.08

    def _extent(self, span):
        history = self.waveform.current
        if history.latest is None:
            return None
        # 时间轴两端留一点边距，边界处的数据仍可见。
        margin = max(0.0001, span * 0.025)
        left = history.earliest - margin
        right = history.latest + margin
        return min(left, right - span), right

    def move(self, action, amount, units=None):
        span = self.zoom_span or self._mode_span(self.waveform.current)
        extent = self._extent(span)
        if not extent:
            return
        left, right = extent
        if right - left <= span * 1.000001:
            return
        if action == "moveto":
            end = left + float(amount) * (right - left) + span
        else:
            end = self.x_bounds[1] + int(amount) * span * (0.88 if units == "pages" else 0.14)
        self._set_end(end, span, extent)
        self.draw()

    def _set_end(self, end, span, extent):
        self.follow = False
        self.end = min(extent[1], max(extent[0] + span, end))

    def _drag_start(self, event):
        self.focus_set()
        self.drag = (event.x, self.x_bounds[1])

    def _drag_move(self, event):
        if self.drag is None:
            return
        span = self.x_bounds[1] - self.x_bounds[0]
        extent = self._extent(span)
        if not extent or extent[1] - extent[0] <= span * 1.000001:
            return
        dx = event.x - self.drag[0]
        if abs(dx) < 2:
            return
        left, right = self.graph_bounds
        self._set_end(self.drag[1] - dx * span / max(1, right - left), span, extent)
        self.draw()

    def _wheel(self, event):
        if not self.manual() or self.waveform.current.latest is None or event.delta == 0:
            return
        if event.state & 0x0004:  # Ctrl + 滚轮仅缩放指针所在的通道。
            for channel, (top, bottom) in self.panes.items():
                if top - 28 <= event.y <= bottom:
                    lower, step = self.display_scales[channel]
                    levels = max(1, abs(event.delta) // 120)
                    offset = -levels if event.delta > 0 else levels
                    index = max(0, min(len(Y_STEPS) - 1, Y_STEPS.index(step) + offset))
                    new_step = Y_STEPS[index]
                    fraction = min(1, (bottom - event.y) / (bottom - top))
                    new_lower = lower + (step - new_step) * Y_DIVISIONS * fraction
                    self.manual_scales[channel] = (round(new_lower / new_step) * new_step, new_step)
                    break
        else:
            multiplier = (0.78 if event.delta > 0 else 1.28) ** (abs(event.delta) / 120)
            old_start, old_end = self.x_bounds
            current = self.waveform.current
            default_span = self._mode_span(current)
            step = (current.period_ms or 1) / 1000
            smallest = max(0.001, min(step * 4, default_span))
            full = max(current.latest - current.earliest, default_span) * 1.12
            new_span = max(smallest, min(full, (old_end - old_start) * multiplier))
            self.zoom_span = new_span
            if not self.follow:
                # 回看时尽量保留鼠标处的时刻，实时跟随时继续以最新点为右端。
                left, right = self.graph_bounds
                fraction = max(0, min(1, (event.x - left) / max(1, right - left)))
                anchor = old_start + (old_end - old_start) * fraction
                self._set_end(anchor + new_span * (1 - fraction), new_span, self._extent(new_span))
        self.draw()
        return "break"

    def draw(self):
        width, height = self.winfo_width(), self.winfo_height()
        if width < 240 or height < 220:
            return
        self.delete("all")
        self.waveform.dirty = False
        if self.current_mode != self.waveform.selected_mode:
            self.current_mode = self.waveform.selected_mode
            self.follow, self.end, self.zoom_span = True, None, None
            self.manual_scales.clear()
            self.drag = None

        history = self.waveform.current
        span = self.zoom_span or self._mode_span(history)
        extent = self._extent(span)
        if extent:
            oldest, latest = extent
            end = latest if self.follow or self.end is None else min(latest, max(oldest + span, self.end))
            self.end = end if not self.follow else None
            start = end - span
            self.x_bounds = (start, end)
            voltage, temperature, triggers = history.section(start, end)
            duration = latest - oldest
            scrollbar = ((start - oldest) / duration, (end - oldest) / duration)
        else:
            voltage, temperature, triggers = (), (), ()
            scrollbar = (0.0, 1.0)
        self.view_changed(*scrollbar, self.follow,
                          voltage[-1][1] if voltage else None,
                          temperature[-1][1] if temperature else None)

        left, right = 70, width - 19
        self.graph_bounds = (left, right)
        gap, top, bottom = 53, 37, height - 47
        middle = (bottom + top - gap) / 2
        self.panes = {"voltage": (top, middle), "temperature": (middle + gap, bottom)}
        self._pane(left, right, *self.panes["voltage"], "voltage", "CH1 电压", "V", voltage, YELLOW, triggers, (0, 5))
        temperature_title = "CH2 温度 · 每块 1 点" if self.current_mode == "continuous" else "CH2 温度"
        self._pane(left, right, *self.panes["temperature"], "temperature", temperature_title, "°C", temperature, CYAN, triggers, (180, 20))

        if extent:
            start, end = self.x_bounds
            for i in range(6):
                x = left + (right - left) * i / 5
                stamp = start + span * i / 5
                anchor = "w" if i == 0 else ("e" if i == 5 else "center")
                tick = (datetime.fromtimestamp(stamp).strftime("%m-%d %H:%M") if span >= 86400
                        else local_time(stamp, span < 300))
                self.create_text(x, bottom + 13, text=tick,
                                 fill=MUTED, font=(MONO, 9), anchor=anchor)
            start_date = datetime.fromtimestamp(start).strftime("%Y-%m-%d")
            end_date = datetime.fromtimestamp(end).strftime("%Y-%m-%d")
            date = end_date if start_date == end_date else f"{start_date} 至 {end_date}"
            note = f"{date}  ·  PC 本地时间（估算）  ·  {short(span*100)} ms/格" if span < 5 else (
                f"{date}  ·  PC 本地时间（估算）  ·  {short(span/10)} s/格"
            )
        else:
            note = "收到采样后显示 PC 本地时间"
        self.create_text((left + right) / 2, bottom + 34, text=note, fill=MUTED, font=(FONT, 10))

    def _pane(self, left, right, top, bottom, channel, title, unit, points, color, triggers, fallback):
        span_y = bottom - top
        self.create_rectangle(left, top, right, bottom, outline="#42616d")
        for i in range(1, 10):
            x = left + (right - left) * i / 10
            self.create_line(x, top, x, bottom, fill=GRID, dash=(2, 4) if i != 5 else ())
        for i in range(1, Y_DIVISIONS):
            y = top + span_y * i / Y_DIVISIONS
            self.create_line(left, y, right, y, fill=GRID, dash=(2, 4) if i != Y_DIVISIONS // 2 else ())
        scale = self.manual_scales.get(channel)
        if scale is None:
            values = [value for _, value, _ in points if value is not None]
            scale = y_scale(values, fallback)
            if self.manual() and values:
                self.manual_scales[channel] = scale
        lower, step = self.display_scales[channel] = scale
        low, high = lower / 10, (lower + Y_DIVISIONS * step) / 10
        self.create_text(left, top - 19, text=title, fill=color, font=(FONT, 11, "bold"), anchor="w")
        self.create_text(right, top - 19, text=f"{y_label(step)} {unit}/格", fill=color,
                         font=(FONT, 9), anchor="e")
        for i in range(0, Y_DIVISIONS + 1, 2):
            text = y_label(lower + step * i)
            self.create_text(left - 7, bottom - span_y * i / Y_DIVISIONS, text=text,
                             anchor="e", fill=color, font=(MONO, 9))
        start, end = self.x_bounds
        to_x = lambda stamp: left + (stamp - start) * (right - left) / (end - start)
        marker_pixels = set()
        for stamp in triggers:
            x = to_x(stamp)
            bucket = int(x // 10)
            if bucket in marker_pixels:
                continue
            marker_pixels.add(bucket)
            self.create_line(x, top, x, bottom, fill=GREEN, dash=(4, 4))
            self.create_polygon(x - 5, top, x + 5, top, x, top + 8, fill=GREEN)

        if not points or not any(y is not None for _, y, _ in points):
            self.create_text((left + right) / 2, (top + bottom) / 2, text="当前窗口无此通道的采样",
                             fill=MUTED, font=(FONT, 10))
            return
        trace, last_segment = [], None
        for stamp, value, segment in pixel_envelope(points, to_x):
            if value is None or segment != last_segment:
                self._trace(trace, color, top, bottom)
                trace = []
            if value is not None:
                y = bottom - (value - low) / (high - low) * span_y
                trace.extend((to_x(stamp), y))
            last_segment = segment
        self._trace(trace, color, top, bottom)

    def _trace(self, points, color, top, bottom):
        if len(points) >= 4 and all(top <= y <= bottom for y in points[1::2]):
            self.create_line(*points, fill=color, width=1.5)
        elif len(points) >= 4:
            # 与网格边缘求交后裁剪，避免纵向放大时把超量程的点压成平顶。
            for i in range(0, len(points) - 2, 2):
                x1, y1, x2, y2 = points[i:i + 4]
                dy = y2 - y1
                if dy == 0:
                    if top <= y1 <= bottom:
                        self.create_line(x1, y1, x2, y2, fill=color, width=1.5)
                    continue
                a, b = sorted(((top - y1) / dy, (bottom - y1) / dy))
                a, b = max(0, a), min(1, b)
                if a <= b:
                    dx = x2 - x1
                    self.create_line(x1 + dx*a, y1 + dy*a, x1 + dx*b, y1 + dy*b,
                                     fill=color, width=1.5)
        elif len(points) == 2:
            x, y = points
            if top <= y <= bottom:
                self.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color, outline="")


def pixel_envelope(points, to_x):
    """缩远时每像素保留先后点与峰谷，减少绘图节点。"""
    previous = None
    extrema = []

    def ordered(entries):
        return sorted(set(entries), key=lambda point: point[0])

    for point in points:
        stamp, value, segment = point
        if value is None:
            yield from ordered(extrema)
            extrema, previous = [], None
            yield point
            continue
        key = (int(to_x(stamp)), segment)
        if key != previous:
            yield from ordered(extrema)
            extrema = [point] * 4
            previous = key
        else:
            extrema[3] = point
            if value < extrema[1][1]:
                extrema[1] = point
            if value > extrema[2][1]:
                extrema[2] = point
    yield from ordered(extrema)

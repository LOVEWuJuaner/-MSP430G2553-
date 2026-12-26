"""MSP430G2553 + TMP117 上位机。使用 Tk 和 Windows COM 串口。"""
from collections import deque
from dataclasses import dataclass
from decimal import InvalidOperation
from queue import Empty, Queue
import threading
import time
import tkinter as tk
from tkinter import ttk

import scope_protocol as p
from scope_history import Waveform
from scope_view import CYAN, FONT, GREEN, MONO, MUTED, YELLOW, ScopeCanvas
from win_serial import WindowsSerial, ports

BG = "#101b25"
PANEL = "#182632"
INPUT = "#0e1921"
TEXT = "#e7eef4"
ACCENT = "#2465b3"
WARN = "#f2ab79"
MODE_NAMES = {mode.name: key for key, mode in p.MODES.items()}


class SerialWorker(threading.Thread):
    """串口由后台线程持有。界面只读写队列。"""
    def __init__(self, name, transport=WindowsSerial):
        super().__init__(daemon=True)
        self.name = name
        self.transport = transport
        self.requests, self.events = Queue(), Queue()
        self.closing = threading.Event()

    def run(self):
        connection = None
        decoder = p.Decoder()
        last_read = time.monotonic()
        last_received = time.time()
        try:
            connection = self.transport(self.name)
            self.events.put(("open", self.name))
            while not self.closing.is_set():
                try:
                    request = self.requests.get_nowait()
                except Empty:
                    request = None
                if request is not None:
                    try:
                        connection.write(request)
                    except OSError as exc:
                        self.events.put(("write_error", str(exc)))
                chunk = connection.read()
                if chunk:
                    last_read = time.monotonic()
                    last_received = time.time()
                    self._frames(decoder, chunk, last_received)
                elif decoder.buffer and time.monotonic() - last_read > 0.7:
                    # 残帧可能来自中途打开串口；间隔超过一帧线时长后尝试恢复。
                    del decoder.buffer[0]
                    self._frames(decoder, b"", last_received)
                    decoder.buffer.clear()
                if not chunk:
                    self.closing.wait(0.008)
        except (OSError, ValueError) as exc:
            self.events.put(("port_error", str(exc)))
        finally:
            if connection is not None:
                connection.close()
            self.events.put(("closed", None))

    def _frames(self, decoder, chunk, received):
        last_count = decoder.bad_crc
        for frame in decoder.feed(chunk):
            self.events.put(("frame", (frame, received)))
        if decoder.bad_crc != last_count:
            self.events.put(("crc", decoder.bad_crc))


@dataclass
class Request:
    command: int
    payload: bytes = b""
    mode: str = ""
    period_ms: float = None
    acked: bool = False


class ScopeApp:
    def __init__(self, root, worker_factory=SerialWorker, port_provider=ports):
        self.root = root
        self.worker_factory = worker_factory
        self.port_provider = port_provider
        self.worker = None
        self.open = False
        self.verified = False
        self.disconnecting = False
        self.run_state = "idle"
        self.sequence = deque()
        self.pending = None
        self.deadline = 0
        self.crc_errors = 0
        self.waveform = Waveform()
        self.settings = {key: [m.period_ms, m.threshold] for key, m in p.MODES.items()}
        self.edit_mode = "continuous"

        self.port = tk.StringVar()
        self.mode = tk.StringVar(value=p.MODES[self.edit_mode].name)
        self.period_label = tk.StringVar()
        self.period = tk.StringVar()
        self.threshold = tk.StringVar()
        self.manual_zoom = tk.BooleanVar(value=False)
        self.temperature_on = tk.BooleanVar(value=True)
        self.voltage_on = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="连接开发板后选择模式，再按开始采样。")
        self.link_label = tk.StringVar(value="未连接")
        self.mode_label = tk.StringVar(value="待机")
        self.voltage_label = tk.StringVar(value="—")
        self.temperature_label = tk.StringVar(value="—")
        self.frame_label = tk.StringVar(value="等待数据")
        self.range_label = tk.StringVar()
        self.history_label = tk.StringVar(value="跟随最新")

        self._build()
        self.refresh_ports()
        self._load_mode()
        self._controls()
        self.root.after(25, self._tick)

    def _build(self):
        root = self.root
        root.title("MSP430 示波器")
        root.geometry("1200x755")
        root.minsize(1040, 700)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.option_add("*TCombobox*Listbox.font", (FONT, 11))
        root.option_add("*TCombobox*Listbox.background", "#e7eef4")
        root.option_add("*TCombobox*Listbox.foreground", "#10202b")
        root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Scope.TCombobox", fieldbackground=INPUT, background=PANEL,
                        foreground=TEXT, arrowcolor=TEXT, bordercolor="#3a5362", padding=5)
        style.map("Scope.TCombobox", fieldbackground=[("readonly", INPUT)], foreground=[("readonly", TEXT)])
        style.configure("Scope.TEntry", fieldbackground=INPUT, foreground=TEXT,
                        insertcolor=TEXT, bordercolor="#3a5362", padding=5)
        style.map("Scope.TEntry", fieldbackground=[("disabled", PANEL)], foreground=[("disabled", MUTED)])

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=20, pady=(15, 10))
        self._label(header, "MSP430 示波器", 20, bold=True, bg=BG).pack(side="left")
        self._label(header, "9600 8N1  ·  V1.3.2", 11, MUTED, bg=BG, font=MONO).pack(side="left", padx=18)
        self._label(header, self.link_label, 11, GREEN, bg=BG).pack(side="right")

        footer = tk.Frame(root, bg=BG)
        footer.pack(side="bottom", fill="x", padx=20, pady=9)
        self.status_line = self._label(footer, self.status, 10, MUTED, bg=BG, wraplength=1000)
        self.status_line.pack(anchor="w")

        main = tk.Frame(root, bg=BG)
        main.pack(fill="both", expand=True, padx=20)
        sidebar = tk.Frame(main, bg=PANEL, highlightbackground="#354a59", highlightthickness=1)
        sidebar.pack(side="right", fill="y", padx=(14, 0))
        sidebar.configure(width=295)
        sidebar.pack_propagate(False)
        screen = tk.Frame(main, bg=PANEL, highlightbackground="#354a59", highlightthickness=1)
        screen.pack(side="left", fill="both", expand=True)
        display_header = tk.Frame(screen, bg=PANEL)
        display_header.pack(fill="x", padx=15, pady=(12, 8))
        self._label(display_header, self.mode_label, 12, GREEN, bold=True).pack(side="left")
        self._label(display_header, self.frame_label, 10, MUTED).pack(side="right")
        self.canvas = ScopeCanvas(screen, self.waveform, self.manual_zoom.get, self._view_changed)
        self.canvas.pack(fill="both", expand=True, padx=10)

        history = tk.Frame(screen, bg=PANEL)
        history.pack(fill="x", padx=15, pady=(4, 0))
        self._label(history, "历史", 10).pack(side="left", padx=(0, 10))
        self.history_slider = ttk.Scrollbar(history, orient="horizontal", command=self.canvas.move)
        self.history_slider.pack(side="left", fill="x", expand=True)
        self._button(history, "回到最新", self.canvas.show_latest).pack(side="right", padx=(10, 0))
        self._label(history, self.history_label, 9, MUTED).pack(side="right", padx=(10, 0))

        readings = tk.Frame(screen, bg=PANEL)
        readings.pack(fill="x", padx=15, pady=(9, 12))
        for name, var, color, side in (("窗口末点 · CH1", self.voltage_label, YELLOW, "left"),
                                        ("窗口末点 · CH2", self.temperature_label, CYAN, "right")):
            box = tk.Frame(readings, bg=PANEL)
            box.pack(side=side, padx=8)
            self._label(box, name, 10, color).pack(anchor="w")
            self._label(box, var, 18, color, font=MONO).pack(anchor="w")

        controls = tk.Frame(sidebar, bg=PANEL)
        controls.pack(fill="both", expand=True, padx=17, pady=13)
        self._label(controls, "连接", 13, bold=True).pack(anchor="w")
        row = tk.Frame(controls, bg=PANEL)
        row.pack(fill="x", pady=(6, 5))
        self.port_box = ttk.Combobox(row, textvariable=self.port, state="readonly",
                                     style="Scope.TCombobox", width=9, font=(MONO, 11))
        self.port_box.pack(side="left", fill="x", expand=True)
        self.refresh_button = self._button(row, "刷新", self.refresh_ports)
        self.refresh_button.pack(side="left", padx=(7, 0))
        self.connect_button = self._button(row, "连接", self.toggle_connection, ACCENT)
        self.connect_button.pack(side="left", padx=(7, 0))
        self.ping_button = self._button(controls, "PING 检查连接", self.ping)
        self.ping_button.pack(fill="x", pady=(2, 9))

        self._label(controls, "采集", 13, bold=True).pack(anchor="w")
        self.mode_box = ttk.Combobox(controls, textvariable=self.mode, values=list(MODE_NAMES), state="readonly",
                                     style="Scope.TCombobox", font=(FONT, 11))
        self.mode_box.pack(fill="x", pady=(5, 7))
        self.mode_box.bind("<<ComboboxSelected>>", self._switch_mode)
        parameters = tk.Frame(controls, bg=PANEL)
        parameters.pack(fill="x")
        parameters.columnconfigure(0, weight=1)
        self.period_row, self.period_entry = self._field(parameters, self.period_label, self.period)
        self.threshold_row, self.threshold_entry = self._field(parameters, "触发阈值 (码)", self.threshold)
        self._label(controls, self.range_label, 9, MUTED, wraplength=245).pack(anchor="w", pady=(3, 7))

        channels = tk.Frame(controls, bg=PANEL)
        channels.pack(fill="x", pady=(0, 8))
        for name, var, color in (("电压 CH1", self.voltage_on, YELLOW), ("温度 CH2", self.temperature_on, CYAN)):
            tk.Checkbutton(channels, text=name, variable=var, bg=PANEL, fg=color, activebackground=PANEL,
                           activeforeground=color, selectcolor=INPUT, font=(FONT, 10),
                           relief="flat", highlightthickness=0).pack(side="left", padx=(0, 10))
        row = tk.Frame(controls, bg=PANEL)
        row.pack(fill="x", pady=(4, 8))
        self.start_button = self._button(row, "开始采样", self.start, ACCENT)
        self.stop_button = self._button(row, "停止", self.stop)
        self.start_button.pack(side="left", fill="x", expand=True)
        self.stop_button.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.force_button = self._button(controls, "强制触发", self.force)
        self.apply_hint = self._label(controls, "选好模式与通道后，点击「开始采样」。",
                                     9, MUTED, wraplength=245)
        self.apply_hint.pack(anchor="w", pady=(8, 0))
        self._label(controls, "显示", 13, bold=True).pack(anchor="w", pady=(16, 3))
        tk.Checkbutton(controls, text="手动缩放", variable=self.manual_zoom, command=self.canvas.set_manual,
                       bg=PANEL, fg=TEXT, activebackground=PANEL, activeforeground=TEXT,
                       selectcolor=INPUT, font=(FONT, 10), highlightthickness=0).pack(anchor="w")
        self._label(controls, "滚轮缩放共用时间轴。\nCtrl + 滚轮单独缩放鼠标所在屏的纵轴。\n拖动网格或滑条回看。",
                    9, MUTED, wraplength=245).pack(anchor="w", pady=(3, 0))

    def _label(self, parent, value, size, fg=TEXT, bold=False, bg=PANEL, font=FONT, **options):
        args = {"textvariable": value} if isinstance(value, tk.Variable) else {"text": value}
        return tk.Label(parent, **args, bg=bg, fg=fg, font=(font, size, "bold" if bold else "normal"),
                        anchor="w", justify="left", **options)

    def _button(self, parent, label, handler, bg="#304657"):
        return tk.Button(parent, text=label, command=handler, bg=bg, fg=TEXT, activebackground="#3c6790",
                         activeforeground="#ffffff", disabledforeground="#8299a6", bd=0, padx=9, pady=6,
                         font=(FONT, 10), cursor="hand2")

    def _field(self, block, label, variable):
        row = tk.Frame(block, bg=PANEL)
        self._label(row, label, 10).pack(side="left")
        entry = ttk.Entry(row, width=10, textvariable=variable, style="Scope.TEntry", font=(MONO, 11))
        entry.pack(side="right")
        return row, entry

    def refresh_ports(self):
        choices = self.port_provider()
        self.port_box["values"] = choices
        if self.port.get() not in choices:
            self.port.set("COM5" if "COM5" in choices else (choices[0] if choices else ""))

    def _switch_mode(self, _event=None):
        self.settings[self.edit_mode] = [self.period.get(), self.threshold.get()]
        self.edit_mode = MODE_NAMES[self.mode.get()]
        self._load_mode()
        self.waveform.select(self.edit_mode)
        self._readings()
        self._controls()

    def _load_mode(self):
        self.period.set(self.settings[self.edit_mode][0])
        self.threshold.set(self.settings[self.edit_mode][1])
        mode = p.MODES[self.edit_mode]
        self.period_label.set("电压间隔 (ms)" if self.edit_mode == "continuous" else "采样间隔 (ms)")
        if mode.minimum:
            self.period_row.grid(row=0, column=0, sticky="ew", pady=3)
        else:
            self.period_row.grid_remove()
        if mode.threshold:
            self.threshold_row.grid(row=1, column=0, sticky="ew", pady=3)
            self.force_button.pack(fill="x", before=self.apply_hint)
        else:
            self.threshold_row.grid_remove()
            self.force_button.pack_forget()
        if self.edit_mode == "single":
            detail = "按一次开始，采一帧后自动待机。"
        else:
            detail = f"周期 {mode.minimum}～{mode.maximum} ms"
            if self.edit_mode == "continuous":
                detail += "\n温度每 64 个电压点读一次"
            elif mode.threshold:
                detail += f" · 阈值 1～{mode.threshold_max} 码"
                detail += "\n温度 128 码 = 1 °C" if self.edit_mode == "temperature" else "\n电压 62 码约为 0.217 V"
        self.range_label.set(detail)

    def _controls(self):
        busy = self.pending is not None or bool(self.sequence)
        available = self.open and not busy and not self.disconnecting
        self.connect_button.configure(text="断开" if self.worker else "连接",
                                      state="disabled" if self.disconnecting else "normal")
        self.refresh_button.configure(state="disabled" if self.worker else "normal")
        self.port_box.configure(state="disabled" if self.worker else "readonly")
        self.ping_button.configure(state="normal" if available else "disabled")
        self.start_button.configure(state="normal" if available and self.verified else "disabled")
        self.stop_button.configure(state="normal" if available else "disabled")
        can_force = (available and self.verified and self.run_state == "trigger"
                     and self.edit_mode == self.waveform.active_mode)
        self.force_button.configure(state="normal" if can_force else "disabled")
        self.mode_box.configure(state="disabled" if busy else "readonly")
        mode = p.MODES[self.edit_mode]
        self.period_entry.configure(state="normal" if mode.minimum and not busy else "disabled")
        self.threshold_entry.configure(state="normal" if mode.threshold and not busy else "disabled")

    def _notify(self, message, error=False):
        self.status.set(message)
        self.status_line.configure(fg=WARN if error else MUTED)

    def _view_changed(self, left, right, following, voltage, temperature):
        self.history_slider.set(left, right)
        self.history_label.set("跟随最新" if following else "历史回看")
        self.voltage_label.set(f"{voltage:.3f} V" if voltage is not None else "—")
        self.temperature_label.set(f"{temperature:.3f} °C" if temperature is not None else "—")

    def toggle_connection(self):
        if self.worker:
            self.disconnecting = True
            self.sequence.clear()
            self.pending = None
            self.worker.closing.set()
            self._controls()
            return
        name = self.port.get()
        if not name:
            self._notify("没有检测到 COM 端口。接入板子后点刷新。", True)
            return
        self.worker = self.worker_factory(name)
        self.worker.start()
        self.link_label.set(f"{name} 正在打开")
        self.crc_errors = 0
        self.run_state = "idle"
        self.waveform.new_connection()
        self._controls()

    def _begin(self, *requests):
        if self.open and not self.disconnecting and self.pending is None and not self.sequence:
            self.sequence.extend(requests)
            self._next()

    def _next(self):
        if self.sequence and self.worker and not self.disconnecting:
            self.pending = self.sequence.popleft()
            self.deadline = time.monotonic() + 2.6
            self.worker.requests.put(p.encode(self.pending.command, self.pending.payload))
        else:
            self.pending = None
        self._controls()

    def ping(self):
        self._notify("正在发送 PING，等待板子确认。")
        self._begin(Request(p.PING))

    def start(self):
        if not self.verified:
            return
        mode = self.edit_mode
        voltage, temperature = self.voltage_on.get(), self.temperature_on.get()
        if (mode in ("continuous", "voltage") and not voltage) or (mode == "temperature" and not temperature):
            self._notify("请勾选该模式需要的采样通道。", True)
            return
        try:
            config, payload, period = p.configure_mode(mode, self.period.get(), self.threshold.get())
        except (ValueError, InvalidOperation) as exc:
            self._notify("请核对采样周期和阈值。" if isinstance(exc, InvalidOperation) else str(exc), True)
            return
        requests = [
            Request(p.SET_MODE, p.MODES[mode].code),
            Request(p.VOLT_ON if voltage else p.VOLT_OFF),
            Request(p.TEMP_ON if temperature else p.TEMP_OFF),
        ]
        if config is not None:
            requests.append(Request(config, payload))
        requests.append(Request(p.START, mode=mode, period_ms=period))
        self._notify(f"正在配置{p.MODES[mode].name}，等各条命令返回 ACK 后启动。")
        self._begin(*requests)

    def stop(self):
        self._notify("正在停止，板子可能先发完整帧再应答。")
        self._begin(Request(p.STOP))

    def force(self):
        self._notify("发送强制触发。等待历史点填满后，板子可接受此命令。")
        self._begin(Request(p.FORCE))

    def _fail(self, message):
        self.pending = None
        self.sequence.clear()
        self._notify(message, True)
        self._controls()

    def _handle_frame(self, frame, received):
        kind = frame[1]
        request = self.pending
        if kind == p.READY:
            if not self.verified and request is None:
                self.link_label.set("收到 READY")
                self.ping()
            elif self.verified and request is None:
                self.run_state = "idle"
                self.verified = False
                self.waveform.new_connection()
                self.mode_label.set("板子已复位")
                self.ping()
            return
        if kind in (p.DATA, p.FAST, p.TRIGGER):
            try:
                accepted = self.waveform.accept(frame, received)
            except ValueError as exc:
                self._notify(str(exc), True)
                return
            if not accepted:
                return
            if kind == p.DATA and request and request.command == p.START and request.mode == "single" and request.acked:
                self.run_state = "idle"
                self.mode_label.set("单点完成 · 待机")
                self._notify("已收到一帧单点数据，再按开始可采下一帧。")
                self._next()
            if kind == p.TRIGGER and self.run_state == "trigger":
                self.mode_label.set("触发波形 · 等待下一次")
            return
        if not request or len(frame) != 6 or frame[2] != request.command:
            return
        if kind == p.ERROR:
            code = frame[3]
            action = p.COMMANDS.get(request.command, f"0x{request.command:02X}")
            tip = "，等历史填满后重试" if request.command == p.FORCE and code == 3 else ""
            self._fail(f"{action}失败（0x{code:02X}）· {p.ERRORS.get(code, '未知错误')}{tip}")
            return
        if kind != p.ACK or frame[3] != 0:
            return
        command = request.command
        if command == p.PING:
            self.verified = True
            self.link_label.set(f"{self.port.get()} 已确认")
            self._notify("PING 已确认双向通信。可选择模式然后开始。")
        elif command == p.SET_MODE:
            self.run_state = "idle"
            self.mode_label.set("待机 · 配置中")
        elif command == p.STOP:
            self.run_state = "idle"
            self.mode_label.set("已停止")
            self._notify("STOP 已确认，保留最后一屏。")
        elif command == p.FORCE:
            self.mode_label.set("正在捕获")
            self._notify("已确认强制触发，等后续点采齐后上传整帧。")
        elif command == p.START:
            self.waveform.begin(request.mode, request.period_ms)
            self.canvas.show_latest()
            if request.mode == "single":
                request.acked = True
                self.run_state = "single"
                self.mode_label.set("正在单点采样")
                self.deadline = time.monotonic() + 1.6
                return
            self.run_state = "trigger" if request.mode in ("voltage", "temperature") else "stream"
            self.mode_label.set("等待触发" if self.run_state == "trigger" else p.MODES[request.mode].name)
            self._notify("已开始。板子预填 64 点后可触发。" if self.run_state == "trigger" else "正在接收采样数据。")
        self._next()

    def _readings(self):
        history = self.waveform.current
        if history.latest is None:
            message = "等待数据"
        elif self.edit_mode == "continuous":
            message = f"64 点/块 · 序号 {history.sequence} · 缺块 {history.dropped}"
        elif self.edit_mode in ("voltage", "temperature"):
            message = f"160 点/事件 · 触发位置以绿色标记"
        else:
            message = f"DATA · 开机 {history.last_time} ms"
        self.frame_label.set(f"波形 · {p.MODES[self.edit_mode].name} · {message}    CRC 错帧 {self.crc_errors}")

    def _tick(self):
        if self.worker:
            for _ in range(100):
                try:
                    kind, data = self.worker.events.get_nowait()
                except Empty:
                    break
                if kind == "open" and not self.disconnecting:
                    self.open = True
                    self.link_label.set(f"{data} 已打开")
                    self.ping()
                elif kind == "frame" and not self.disconnecting:
                    self._handle_frame(*data)
                elif kind == "crc":
                    self.crc_errors = data
                    self._readings()
                elif kind == "write_error" and not self.disconnecting:
                    self.verified = False
                    self.link_label.set("串口写入失败")
                    self._fail(f"Windows 串口写入失败 · {data}。请断开软件连接并重新插拔 USB。")
                elif kind == "port_error" and not self.disconnecting:
                    self.verified = False
                    self._fail(f"串口错误 · {data}。请检查 USB 和其他占用 COM 口的软件。")
                elif kind == "closed":
                    if self.disconnecting:
                        self._notify("串口已断开。")
                    self.worker = None
                    self.open = self.verified = self.disconnecting = False
                    self.run_state = "idle"
                    self.link_label.set("未连接")
                    self.mode_label.set("未连接")
                    self.pending = None
                    self.sequence.clear()
                    self._controls()
                    break
        if self.pending and time.monotonic() >= self.deadline:
            request = self.pending
            if request.command == p.PING:
                self.link_label.set("等待握手")
            message = ("已收到 START 确认，等待单点 DATA 超时。" if request.acked else
                       f"{p.COMMANDS.get(request.command, '命令')}应答超时，检查板子是否运行后重试。")
            self._fail(message)
        if self.waveform.dirty:
            self._readings()
            self.canvas.draw()
        self.root.after(25, self._tick)

    def close(self):
        if self.worker:
            self.worker.closing.set()
        self.root.destroy()


def main():
    root = tk.Tk()
    ScopeApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

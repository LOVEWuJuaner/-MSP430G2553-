"""保留每种模式的历史，按固件计时和 PC 收帧时刻建立本地时间轴。"""
from bisect import bisect_left, bisect_right, insort_right
from dataclasses import dataclass, field
import time

from scope_protocol import DATA, FAST, MODES, TRIGGER, spot_values, wave_values

FULL_SCALE_V = 3.58
UART_BYTES_PER_SECOND = 9600 / 10
HISTORY_CAPACITY = 130_000


def adc_to_volts(code):
    return None if code is None else code * FULL_SCALE_V / 1023


def point_position(points, stamp, after=False):
    """在时间列查找位置，允许同一时刻的无效样本含 None。"""
    left, right = 0, len(points)
    while left < right:
        mid = (left + right) // 2
        when = points[mid][0]
        if when < stamp or (after and when == stamp):
            left = mid + 1
        else:
            right = mid
    return left


@dataclass
class History:
    voltage: list = field(default_factory=list)
    temperature: list = field(default_factory=list)
    triggers: list = field(default_factory=list)
    earliest: float = None
    latest: float = None
    period_ms: float = None
    last_time: int = None
    sequence: int = None
    dropped: int = 0

    def extend(self, channel, points):
        target = self.voltage if channel == "voltage" else self.temperature
        if not points:
            return
        if not target or points[0][:1] >= target[-1][:1]:
            target.extend(points)
        else:
            for point in points:
                # 偶尔出现跨中心时刻或重启时，保持历史按时间排序。
                at = point_position(target, point[0], True)
                target.insert(at, point)
        if len(target) > HISTORY_CAPACITY:
            del target[:max(1024, len(target) - HISTORY_CAPACITY)]
        self.earliest = min(p[0][0] for p in (self.voltage, self.temperature) if p)
        self.latest = max(p[-1][0] for p in (self.voltage, self.temperature) if p)
        cutoff = bisect_left(self.triggers, self.earliest)
        if cutoff:
            del self.triggers[:cutoff]

    def add_trigger(self, stamp):
        insort_right(self.triggers, stamp)
        if len(self.triggers) > 2048:
            del self.triggers[:-2048]

    @staticmethod
    def _slice(points, start, end):
        return points[point_position(points, start):point_position(points, end, True)]

    def section(self, start, end):
        return (self._slice(self.voltage, start, end), self._slice(self.temperature, start, end),
                self.triggers[bisect_left(self.triggers, start):bisect_right(self.triggers, end)])


class Waveform:
    def __init__(self):
        self.histories = {mode: History() for mode in MODES}
        self.selected_mode = "slow"
        self.active_mode = None
        self.period_ms = None
        self.segment = 0
        self.spot_clock = None
        self.spot_session = None
        self.fast_clock = None
        self.dirty = True

    @property
    def current(self):
        return self.histories[self.selected_mode]

    def select(self, mode):
        self.selected_mode = mode
        self.dirty = True

    def new_connection(self):
        self.active_mode = None
        self.period_ms = None
        self.spot_clock = self.spot_session = self.fast_clock = None
        self.segment += 1
        self.dirty = True

    def begin(self, mode, period_ms):
        self.active_mode, self.period_ms = mode, period_ms
        self.histories[mode].period_ms = period_ms
        self.fast_clock = None
        self.spot_session = None
        self.segment += 1
        self.dirty = True

    def _spot_time(self, raw, received, frame_length):
        if self.spot_clock is None:
            stamp = received - frame_length / UART_BYTES_PER_SECOND
        else:
            previous_raw, previous_time = self.spot_clock
            delta = (raw - previous_raw) & 0xFFFFFFFF
            if delta >= 0x80000000:
                stamp = received - frame_length / UART_BYTES_PER_SECOND
                self.spot_session = None
                self.segment += 1
            else:
                stamp = previous_time + delta / 1000
        self.spot_clock = (raw, stamp)
        return stamp

    def accept(self, frame, received=None):
        received = time.time() if received is None else received
        kind = frame[1]
        if kind == DATA:
            mode = self.active_mode if self.active_mode in ("single", "slow") else "slow"
            history = self.histories[mode]
            raw_ms, adc, temp = spot_values(frame)
            stamp = self._spot_time(raw_ms, received, len(frame))
            if self.spot_session is not None and self.period_ms and stamp - self.spot_session > 3 * self.period_ms / 1000:
                self.segment += 1
            self.spot_session = stamp
            history.last_time = raw_ms
            history.extend("voltage", [(stamp, adc_to_volts(adc), self.segment)])
            history.extend("temperature", [(stamp, temp, self.segment)])
        elif kind in (FAST, TRIGGER):
            channel, index, points, aux = wave_values(frame)
            mode = "fast" if kind == FAST else channel
            if self.active_mode != mode or not self.period_ms:
                # 未发送并确认采样周期时，波形帧本身无法还原时轴。
                return False
            history = self.histories[mode]
            step = self.period_ms / 1000
            end = received - len(frame) / UART_BYTES_PER_SECOND
            if kind == FAST:
                if self.fast_clock is not None:
                    previous_seq, previous_end = self.fast_clock
                    delta = (index - previous_seq) & 0xFFFF
                    if delta == 0:
                        return False
                    if delta >= 0x8000:
                        self.segment += 1
                    else:
                        end = previous_end + delta * len(points) * step
                        if delta > 1:
                            self.segment += 1
                            history.dropped += delta - 1
                self.fast_clock = (index, end)
                history.sequence = index
            else:
                if index >= len(points):
                    raise ValueError("触发位置超出波形范围")
                self.segment += 1
                history.add_trigger(end - (len(points) - 1 - index) * step)
            start = end - (len(points) - 1) * step
            values = tuple(adc_to_volts(point) for point in points) if channel == "voltage" else points
            history.extend(channel, [(start + i * step, v, self.segment) for i, v in enumerate(values)])
            other = "temperature" if channel == "voltage" else "voltage"
            aux_value = aux if other == "temperature" else adc_to_volts(aux)
            # 快速块的辅助温度每块只有一点，分别按块到达顺序保存。
            history.extend(other, [(end, aux_value, self.segment)])
        else:
            return False
        self.dirty = True
        return True

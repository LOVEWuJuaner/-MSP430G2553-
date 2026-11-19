"""MSP430 V1.3.1 组帧、解帧和采样参数。"""
from binascii import crc_hqx
from dataclasses import dataclass
from decimal import Decimal
import struct

PING, START, STOP, TEMP_ON, TEMP_OFF, VOLT_ON, VOLT_OFF = range(1, 8)
SET_RATE, SET_MODE, SNAP, TRIG_CFG, FORCE = range(8, 13)
DATA, FAST, TRIGGER = 0x10, 0x11, 0x12
ACK, ERROR, READY = 0x80, 0x81, 0x82
RX_LENGTHS = {DATA: 12, FAST: 136, TRIGGER: 328, ACK: 6, ERROR: 6, READY: 4}
ERRORS = {1: "参数越界", 2: "消息方向错误", 3: "当前模式或状态不允许此操作"}
COMMANDS = {
    PING: "PING", START: "START", STOP: "STOP", TEMP_ON: "温度开启", TEMP_OFF: "温度关闭",
    VOLT_ON: "电压开启", VOLT_OFF: "电压关闭", SET_RATE: "设置周期",
    SET_MODE: "选择模式", TRIG_CFG: "设置触发", FORCE: "强制触发",
}


@dataclass(frozen=True)
class Mode:
    name: str
    code: bytes
    period_ms: str
    minimum: str = ""
    maximum: str = ""
    threshold: str = ""
    threshold_max: int = 0


MODES = {
    "single": Mode("单点采样", b"\x01\x00", ""),
    "slow": Mode("慢速连续", b"\x02\x00", "50", "20", "60000"),
    "fast": Mode("快速连续", b"\x02\x01", "3", "3", "50"),
    "voltage": Mode("电压条件", b"\x03\x00", "0.10", "0.05", "10", "62", 1023),
    "temperature": Mode("温度条件", b"\x03\x01", "50", "20", "1000", "128", 65535),
}


def encode(message_type, payload=b""):
    body = bytes((0xAA, message_type)) + payload
    return body + crc_hqx(body, 0xFFFF).to_bytes(2, "big")


def configure_mode(mode_key, period_text, threshold_text):
    """将界面中统一的毫秒转换为固件使用的单位。"""
    mode = MODES[mode_key]
    if mode_key == "single":
        return None, None, None
    period = Decimal(period_text)
    if not period.is_finite() or not Decimal(mode.minimum) <= period <= Decimal(mode.maximum):
        raise ValueError(f"周期范围为 {mode.minimum}～{mode.maximum} ms")
    ticks = period * (100 if mode_key == "voltage" else 1)
    if ticks != ticks.to_integral_value():
        raise ValueError("电压条件的周期步长为 0.01 ms" if mode_key == "voltage" else "周期请填整数毫秒")
    if mode.threshold:
        threshold = int(threshold_text)
        if not 1 <= threshold <= mode.threshold_max:
            raise ValueError(f"触发阈值范围为 1～{mode.threshold_max} 码")
        return TRIG_CFG, struct.pack("<HH", threshold, int(ticks)), float(period)
    return SET_RATE, struct.pack("<H", int(ticks)), float(period)


class Decoder:
    """在字节流中按类型查长并校验 CRC，兼容粘包、半帧及载荷里的 AA。"""
    def __init__(self):
        self.buffer = bytearray()
        self.bad_crc = 0

    def feed(self, chunk):
        self.buffer.extend(chunk)
        frames = []
        while True:
            start = self.buffer.find(b"\xAA")
            if start < 0:
                self.buffer.clear()
                break
            if start:
                del self.buffer[:start]
            if len(self.buffer) < 2:
                break
            size = RX_LENGTHS.get(self.buffer[1])
            if size is None:
                del self.buffer[0]
                continue
            if len(self.buffer) < size:
                break
            frame = bytes(self.buffer[:size])
            if crc_hqx(frame[:-2], 0xFFFF) != int.from_bytes(frame[-2:], "big"):
                self.bad_crc += 1
                del self.buffer[0]
                continue
            frames.append(frame)
            del self.buffer[:size]
        return frames


def spot_values(frame):
    timestamp, temperature, voltage_low, packed = struct.unpack_from("<IhBB", frame, 2)
    status = packed >> 2
    temperature = temperature / 128.0 if status & 4 else None
    voltage = voltage_low + 256 * (packed & 3) if status & 8 else None
    return timestamp, voltage, temperature


def wave_values(frame):
    if frame[1] == FAST:
        sequence, temperature = struct.unpack_from("<Hh", frame, 2)
        voltage = struct.unpack_from("<64H", frame, 6)
        return "voltage", sequence, voltage, None if temperature == -32768 else temperature / 128.0
    kind, trigger = frame[2:4]
    if kind == 0:
        temperature = struct.unpack_from("<h", frame, 4)[0]
        return "voltage", trigger, struct.unpack_from("<160H", frame, 6), (
            None if temperature == -32768 else temperature / 128.0
        )
    if kind == 1:
        voltage = struct.unpack_from("<H", frame, 4)[0]
        temperatures = tuple(value / 128.0 for value in struct.unpack_from("<160h", frame, 6))
        return "temperature", trigger, temperatures, None if voltage == 65535 else voltage
    raise ValueError("未知触发通道")

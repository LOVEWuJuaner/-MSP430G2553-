"""Windows COM 串口。通过标准库 ctypes 调用 Win32，使用 9600 8N1。"""
import ctypes as c
from ctypes import wintypes as w
import os
import re


def ports():
    import winreg
    names = set()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                value = winreg.EnumValue(key, i)[1]
                if isinstance(value, str) and re.fullmatch(r"COM[0-9]+", value, re.I):
                    names.add(value.upper())
    except FileNotFoundError:
        pass
    return sorted(names, key=lambda name: int(name[3:]))


class DCB(c.Structure):
    _fields_ = [
        ("length", w.DWORD), ("baud", w.DWORD), ("flags", w.DWORD),
        ("reserved", w.WORD), ("xon_limit", w.WORD), ("xoff_limit", w.WORD),
        ("data_bits", w.BYTE), ("parity", w.BYTE), ("stop_bits", w.BYTE),
        ("xon", c.c_char), ("xoff", c.c_char), ("error", c.c_char),
        ("eof", c.c_char), ("event", c.c_char), ("reserved_1", w.WORD),
    ]


class Timeouts(c.Structure):
    _fields_ = [(name, w.DWORD) for name in (
        "read_interval", "read_multiplier", "read_constant", "write_multiplier", "write_constant"
    )]


class WindowsSerial:
    def __init__(self, port):
        if os.name != "nt":
            raise OSError("此版本使用 Windows COM 串口")
        if not re.fullmatch(r"COM[0-9]+", port, re.I):
            raise ValueError("请选择有效的 COM 端口")
        self.api = c.WinDLL("kernel32", use_last_error=True)
        self._bind()
        self.handle = self.api.CreateFileW(
            "\\\\.\\" + port, 0xC0000000, 0, None, 3, 0, None
        )
        if self.handle == c.c_void_p(-1).value:
            raise c.WinError(c.get_last_error())
        try:
            state = DCB()
            state.length = c.sizeof(DCB)
            self._check(self.api.GetCommState(self.handle, c.byref(state)))
            state.baud, state.data_bits, state.parity, state.stop_bits = 9600, 8, 0, 0
            # 二进制传输，禁用 RTS/CTS、DTR/DSR 和 XON/XOFF。
            state.flags = 1
            state.xon, state.xoff = b"\x11", b"\x13"
            self._check(self.api.SetCommState(self.handle, c.byref(state)))
            # 读立即返回已有字节；写有超限保护，串口线程可释放端口。
            timeouts = Timeouts(0xFFFFFFFF, 0, 0, 0, 1000)
            self._check(self.api.SetCommTimeouts(self.handle, c.byref(timeouts)))
            self.read_buffer = c.create_string_buffer(1024)
        except BaseException:
            self.close()
            raise

    def _bind(self):
        signatures = {
            "CreateFileW": (w.HANDLE, [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE]),
            "GetCommState": (w.BOOL, [w.HANDLE, c.POINTER(DCB)]),
            "SetCommState": (w.BOOL, [w.HANDLE, c.POINTER(DCB)]),
            "SetCommTimeouts": (w.BOOL, [w.HANDLE, c.POINTER(Timeouts)]),
            "ReadFile": (w.BOOL, [w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p]),
            "WriteFile": (w.BOOL, [w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p]),
            "CloseHandle": (w.BOOL, [w.HANDLE]),
        }
        for name, (result, args) in signatures.items():
            function = getattr(self.api, name)
            function.restype, function.argtypes = result, args

    @staticmethod
    def _check(result):
        if not result:
            raise c.WinError(c.get_last_error())

    def read(self):
        count = w.DWORD()
        self._check(self.api.ReadFile(self.handle, self.read_buffer, len(self.read_buffer), c.byref(count), None))
        return self.read_buffer.raw[:count.value]

    def write(self, data):
        count = w.DWORD()
        packet = c.create_string_buffer(data, len(data))
        self._check(self.api.WriteFile(self.handle, packet, len(data), c.byref(count), None))
        if count.value != len(data):
            raise TimeoutError("Windows 未完成串口写入")

    def close(self):
        if self.handle is not None:
            self.api.CloseHandle(self.handle)
            self.handle = None

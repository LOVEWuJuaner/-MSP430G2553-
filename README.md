# MSP430G2553 温度 / 电压采集与 PC 示波器系统

**V1.3.2** 使用 TI MSP430G2553 采集电压和温度，通过二进制串口协议将测量数据上传到 PC。示波器上位机提供单点采样、连续采样、电压条件和温度条件四种模式。

## 1. 功能特性

1. 双通道采集：CH1 电压（片内 ADC10，A4 / P1.4），CH2 温度（外置 TMP117，软件 I²C，P1.6 / P1.7）。
2. 四种采样模式：单点、连续分块、电压条件触发、温度条件触发；条件模式支持 160 点触发波形与手动强制触发。
3. 自定义二进制协议：`AA | Type | Payload | CRC16` 帧结构，CRC-16/CCITT-FALSE 校验，一问一答控制 + 异步波形上传。
4. PC 上位机：Python + Tkinter 双屏示波器，支持时间轴回看、鼠标缩放、历史缓存与按模式分通道保存。
5. P1.0 红灯状态指示（待机呼吸、采样闪烁、捕获常亮、RX 溢出三闪），S2 按键（P1.3）手动触发。

## 2. 系统架构

```
   TMP117 温度 ──I²C(P1.6/P1.7)─┐
                                ├──▶ MSP430G2553 ──UART 9600 8N1──▶ PC 上位机
   A4 电压 ──────ADC10(P1.4)────┘     采集 / 组帧 / CRC        解帧 / 双屏波形显示
                                       (下位机  V1.3.2)          (上位机  V1.3.2)
```

下位机为 `while` 主循环 + `switch` 命令分派，定时器驱动采样，UART 中断负责收发；上位机由串口线程持续解帧，主线程负责绘图与交互。历史波形按模式、通道保存在上位机内存中，退出程序后清除。

## 3. 目录结构

```
.
├── MSP430G2553/          # 下位机固件（C，TI CCS 工程）
│   ├── README.md            固件说明、CCS 构建、采样与验证
│   ├── PROTOCOL.md          V1.3.2 通信协议完整定义
│   ├── SSCOM_TEST_COMMANDS.md   SSCOM 测试命令对照表
│   ├── build.ps1            PowerShell 一键编译脚本
│   └── *.c / *.h            主程序、波形、协议、串口、时钟、ADC、I²C、TMP117 等模块
└── PC/                   # PC 上位机（Python 3.8+ / Tkinter）
    ├── 启动上位机.cmd        Windows 一键启动
    ├── msp430_scope.py       界面、串口线程与操作流程
    ├── scope_protocol.py     组帧、拆帧与参数校验
    ├── scope_history.py      时间轴、校准与历史缓存
    ├── scope_view.py         双屏波形、平移与缩放
    └── win_serial.py         Windows 串口封装
```

## 4. 硬件与接线

| 功能 | 引脚 / 设置 |
| --- | --- |
| UART | RX = P1.1，TX = P1.2，与 PC 收发交叉并共地 |
| TMP117 | P1.6 = SCL，P1.7 = SDA，GPIO 软件 I²C，外部上拉，7 位地址 `0x48` |
| 电压采集 | ADC10 A4 / P1.4，参考 AVcc / AVss |
| 红色 LED / S2 按键 | P1.0 / P1.3（低有效） |
| 串口参数 | 9600 baud，8N1，无流控 |
| 时钟 | 8 MHz 出厂校准 DCO，MCLK 8 MHz，SMCLK 分频至 1 MHz |

完整电气细节与默认状态见 [PROTOCOL.md 第 1 节](MSP430G2553/PROTOCOL.md)。

## 5. 通信协议概览

帧格式：`AA | Type | Payload | CRC_H CRC_L`，无独立长度字段，按 Type 查长度；多字节整数低字节先发，CRC 高字节先发。CRC-16/CCITT-FALSE（多项式 `0x1021`，初值 `0xFFFF`，不反射）。

**PC → MCU 主要命令：**

| Type | 名称 | 作用 |
| --- | --- | --- |
| `01` | PING | 连通确认，关闭重复 READY |
| `02` / `03` | START / STOP | 启动 / 停止所选模式 |
| `04` / `05` | TEMP_ON / TEMP_OFF | 温度通道开关 |
| `06` / `07` | VOLT_ON / VOLT_OFF | 电压通道开关 |
| `08` | SET_RATE | 设置连续采样电压周期（ms） |
| `09` | SET_MODE | 选择主 / 子模式 |
| `0A` | SINGLE_SNAP | 旧版兼容，单点直接回 DATA |
| `0B` / `0C` | TRIG_CFG / TRIG_FORCE | 配置条件触发 / 强制触发 |

**MCU → PC 主要帧：**

| Type | 名称 | 总字节 | 说明 |
| --- | --- | ---: | --- |
| `10` | DATA | 12 | 单点采样，含开机毫秒时间戳 |
| `11` | WAVE_STREAM | 136 | 连续采样，64 个电压点 + 1 个温度值 |
| `12` | WAVE_TRIG | 328 | 条件触发，160 点波形 |
| `80` / `81` / `82` | ACK / ERROR / READY | 6 / 6 / 4 | 应答、错误、链路就绪 |

PC 每次只发一条命令并等待应答（建议超时 ≥ 1 s），同时处理异步的 DATA / WAVE / READY。完整帧定义、编码与错误码见 [PROTOCOL.md](MSP430G2553/PROTOCOL.md)，可直接粘贴的测试命令见 [SSCOM_TEST_COMMANDS.md](MSP430G2553/SSCOM_TEST_COMMANDS.md)。

## 6. 采样模式

| 主 / 子模式 | 输出 | 周期及默认值 | P1.0 红灯 |
| --- | --- | --- | --- |
| `01 00` 单点 | START → ACK + 1 帧 DATA | 按需 | 执行时亮约 120 ms |
| `02 01` 连续采样 | 周期性 WAVE_STREAM | 电压 3～50 ms，默认 3 ms | 5 Hz 闪烁 |
| `03 00` 电压条件 | 160 点 WAVE_TRIG | 每单位 10 μs，默认 100 μs | 预填 / 武装双闪，捕获常亮 |
| `03 01` 温度条件 | 160 点 WAVE_TRIG | 20～1000 ms，默认 50 ms | 同上 |

上位机默认选择连续采样（02 01）。电压间隔默认为 3 ms，每块包含 64 个电压点。开启温度通道时，每块结束后读取一次温度。固件保留 02 00 周期 DATA 模式供旧控制端使用。

条件采样每次上传 160 个主通道样点，包括触发前 64 点、触发点和后续 95 点。触发点的索引为 64（十六进制 40）。

## 7. 快速开始

### 7.1 下位机固件

1. 在 TI Code Composer Studio（CCS）中新建 MSP430G2553 工程，将 `MSP430G2553/` 下全部 `.c` / `.h` 加入并替换示例 `main.c`。
2. 使用芯片自带链接文件，优化级别 2（速度），栈 96 字节、堆 0 字节，保留出厂标定区。
3. 已安装 CCS 8.2 时，可在 `MSP430G2553/` 目录运行 `./build.ps1`，按需传 `-CcsRoot`、`-CompilerRoot`、`-BuildDirectory`，生成 `firmware.out` / `.map` / 汇编清单。
4. 将 `.out` 烧录到 G2553。RAM 占用 508 / 512 字节（含 96 字节栈），详见 [MSP430G2553/README.md](MSP430G2553/README.md)。

### 7.2 PC 上位机

1. 环境：Windows + Python 3.8+（含 Tkinter） + 可用串口。
2. 连接开发板，关闭占用同一 COM 口的 SSCOM 等串口工具。
3. 双击 `PC/启动上位机.cmd`（等价于在该目录运行 `python msp430_scope.py`）。
4. 选择 COM 口 → 连接 → 握手成功后选择模式、勾选通道 → 开始采样；停止后波形保留可回看。

界面与操作细节（缩放、历史回看、电压校准 `V = ADC × 3.58 / 1023`）见 [PC/README.md](PC/README.md)。

## 8. 文档索引

| 文档 | 内容 |
| --- | --- |
| [MSP430G2553/README.md](MSP430G2553/README.md) | 固件模块职责、CCS 构建、RAM 占用、采样与验证 |
| [MSP430G2553/PROTOCOL.md](MSP430G2553/PROTOCOL.md) | V1.3.2 协议：接线、帧格式、命令、模式、DATA / 波形编码 |
| [MSP430G2553/SSCOM_TEST_COMMANDS.md](MSP430G2553/SSCOM_TEST_COMMANDS.md) | 现成 HEX 命令、推荐实测顺序、异常边界、二进制对照 |
| [PC/README.md](PC/README.md) | 上位机启动、四种采样模式、缩放与历史、源文件说明 |

器件参考：[MSP430G2553 数据手册](https://www.ti.com/lit/ds/symlink/msp430g2553.pdf) · [MSP430x2xx/G2xx 用户指南](https://www.ti.com/lit/ug/slau144k/slau144k.pdf) · [TMP117 数据手册](https://www.ti.com/lit/ds/symlink/tmp117.pdf)。

## 9. 版本说明

- 下位机固件 / 通信协议：**V1.3.2**（见 `PROTOCOL.md`、`SSCOM_TEST_COMMANDS.md`）。
- PC 上位机 **V1.3.2** 通过 START 启动所选采样模式。修改模式、通道或间隔后，重新点击“开始采样”使配置生效。
- DATA 帧固定为 12 字节。上位机按此长度解码，无法直接解析早期的 10 字节 DATA 帧。

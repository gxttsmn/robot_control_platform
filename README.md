# CAN数据桥接系统

CAN数据接收、解析、发送系统，支持双向通信（接收反馈数据 + 下发控制指令）

## 项目结构

```
rk3588_control_platform/
├── can_parser/              # CAN协议解析器
│   ├── can_parser.py        # CAN协议解析器（接收数据解析）
│   ├── can_encoder.py       # CAN协议编码器（发送数据编码）
│   ├── protocols.json      # 协议定义文件
│   └── example.py
├── can_receiver/           # CAN数据接收器
│   ├── __init__.py
│   └── can_receiver.py     # 实际CAN总线接收器
├── can_sender/             # CAN数据发送器
│   ├── __init__.py
│   └── can_sender.py       # 实际CAN总线发送器
├── simulator/               # CAN数据模拟器
│   ├── __init__.py
│   └── can_simulator.py
├── bridge/                  # 数据桥接模块
│   ├── __init__.py
│   ├── data_converter.py   # 数据转换器
│   ├── websocket_server.py # WebSocket服务器
│   └── websocket_client.py # WebSocket客户端
├── http_api/               # HTTP API服务
│   ├── __init__.py
│   ├── api_server.py       # HTTP API服务器
│   ├── data_store.py       # 数据存储
│   └── README.md
├── main.py                  # 主程序入口
├── video_feed/              # 视频推流/预览（独立运行，可选）
│   └── realsense_rtmp_push.py # RealSense 采集 + FFmpeg 推流 RTMP / debug HTTP 预览
├── requirements.txt         # 依赖列表
└── README.md               # 本文件
```

## 功能

1. **CAN数据接收** - 从实际CAN总线或模拟器接收数据
2. **协议解析** - 使用can_parser解析CAN数据
3. **数据转换** - 将解析结果转换为前端格式
4. **WebSocket通信** - 通过WebSocket实时推送数据到前端
5. **HTTP API** - 提供RESTful API接口获取数据和下发控制指令
6. **控制指令下发** - 支持通过HTTP API下发控制指令到CAN总线（需实际CAN模式）
7. **视频推流/预览（可选，独立运行）** - RealSense 视频采集脚本，可单独启动用于推送 RTMP 或提供本地 HTTP 预览

## 安装依赖

```bash
pip install -r requirements.txt
```

## 使用方法

### 1. 运行主程序

#### 模拟器模式（默认，用于调试）

```bash
# 使用模拟器生成测试数据
python main.py
```

#### 实际CAN总线模式（生产环境）

```bash
# 使用实际CAN总线（Linux，socketcan接口）
python main.py --real-can --can-channel can0

# 完整配置
python main.py --real-can --can-interface socketcan --can-channel can0 --can-bitrate 500000

# Windows系统（PCAN接口）
python main.py --real-can --can-interface pcan --can-channel PCAN_USBBUS1
```

### 2. 数据获取方式

#### WebSocket（实时推送）
- 地址: `ws://localhost:8360`
- 自动推送所有解析后的CAN数据

#### HTTP API（查询数据）
- 获取所有数据: `GET http://localhost:8080/api/all`
- 获取特定协议: `GET http://localhost:8080/api/battery_bms_status`
- 健康检查: `GET http://localhost:8080/api/health`

### 3. 控制指令下发（仅实际CAN模式）

#### 下发底盘控制指令

```bash
curl -X POST http://localhost:8080/api/chassis_control_command \
  -H "Content-Type: application/json" \
  -d '{
    "target_gear": "D档",
    "target_speed": 1.5,
    "target_steering_angle": 15.0,
    "target_brake": 0
  }'
```

#### 下发IO控制指令

```bash
curl -X POST http://localhost:8080/api/chassis_io_command \
  -H "Content-Type: application/json" \
  -d '{
    "io_enable": true,
    "turn_signal": "左转向",
    "contour_light": true,
    "force_power": false
  }'
```

详细API文档请参考 [http_api/README.md](http_api/README.md)

## 数据流程

### 接收流程（CAN → 前端）

```
CAN总线/模拟器
    ↓
CAN接收器 (can_receiver/)
    ↓
CAN解析器 (can_parser/can_parser.py)
    ↓
数据转换器 (bridge/data_converter.py)
    ↓
数据存储 (http_api/data_store.py) + WebSocket服务器 (bridge/websocket_server.py)
    ↓
前端界面 / HTTP API
```

### 发送流程（前端 → CAN）

```
前端界面 / HTTP API
    ↓
HTTP API服务器 (http_api/api_server.py)
    ↓
CAN协议编码器 (can_parser/can_encoder.py)
    ↓
CAN发送器 (can_sender/)
    ↓
CAN总线
```

## 模块说明

### simulator/ - CAN数据模拟器
- `can_simulator.py`: 模拟CAN总线数据生成
- 支持两个CAN协议的数据生成
- 支持注册回调函数接收数据

### bridge/ - 数据桥接模块
- `data_converter.py`: 将解析结果转换为前端JSON格式
- `websocket_client.py`: WebSocket客户端，连接到前端服务器

### can_parser/ - CAN协议解析器
- `can_parser.py`: CAN协议解析器（接收数据解析）
- `can_encoder.py`: CAN协议编码器（发送数据编码）
- `protocols.json`: 协议定义文件

### can_receiver/ - CAN数据接收器
- `can_receiver.py`: 实际CAN总线接收器（使用python-can库）

### can_sender/ - CAN数据发送器
- `can_sender.py`: 实际CAN总线发送器（使用python-can库）

### http_api/ - HTTP API服务
- `api_server.py`: HTTP API服务器（Flask）
- `data_store.py`: 数据存储（线程安全）

## 数据格式

发送到前端的数据格式请参考 `bridge/data_converter.py` 中的转换函数。

## 命令行参数

```bash
python main.py [选项]

选项:
  --host TEXT              WebSocket服务器监听地址 (默认: localhost)
  --port INT               WebSocket服务器监听端口 (默认: 8360)
  --real-can               启用实际CAN总线模式（默认: 模拟器模式）
  --can-interface TEXT     CAN接口类型 (默认: socketcan)
  --can-channel TEXT       CAN通道名称 (默认: can0)
  --can-bitrate INT        CAN总线波特率 (默认: 500000)
  --http-api-host TEXT     HTTP API服务器监听地址 (默认: 0.0.0.0)
  --http-api-port INT      HTTP API服务器端口 (默认: 8080)
  --disable-http-api       禁用HTTP API服务
  --show-unknown-can-ids   显示所有未知CAN ID的日志（默认: 只显示第一次遇到的未知CAN ID）

  # navigation_api_server（可选）
  --enable-navigation-api    启用 navigation_api_server/ros2_http.py 服务（子进程方式启动，默认: 关闭）
  -h, --help               显示帮助信息
```

详细参数说明请参考 [docs/CAN_USAGE.md](docs/CAN_USAGE.md)

## 视频推流/预览功能（RealSense，独立运行）

本工程提供 `video_feed/realsense_rtmp_push.py`，用于：
- **prod 模式**：采集 RealSense 彩色流，通过 FFmpeg 编码为 H.264，并推送到 RTMP 地址（例如华为云 RTMP）。
- **debug 模式**：在本地启动 HTTP 预览（MJPEG），便于局域网调试查看画面与简单指标。

### 启动方式（独立运行）

#### 1) prod：推送 RTMP

```bash
python video_feed/realsense_rtmp_push.py --mode prod --rtmp-url "rtmp://<服务器IP>:1935/live/<stream_key>"
```

#### 2) debug：本地 HTTP 预览

```bash
python video_feed/realsense_rtmp_push.py --mode debug --debug-http-host 0.0.0.0 --debug-http-port 8184
```

### 依赖与注意事项

- **依赖**：需要系统安装 `ffmpeg`；Python 侧需要 `pyrealsense2`、`opencv-python`、`flask`、`numpy` 等（建议在部署环境按需安装）。
- **端口**：debug 模式会监听 `--debug-http-host:--debug-http-port`，云服务器需要放行对应端口的安全组/防火墙规则。
- **独立运行**：视频推流脚本需要单独启动，不再通过 `main.py` 管理。如需开机自启，建议单独配置 systemd 服务。

## 更新记录

- `video_feed/realsense_rtmp_push.py` 支持通过命令行覆盖：RTMP 地址、分辨率、帧率、debug HTTP 地址与端口。
- 视频推流服务已改为独立运行，不再通过 `main.py` 管理，便于灵活部署和管理。

## 注意事项

1. **模拟器模式**：默认使用模拟器，方便调试和开发
2. **实际CAN模式**：需要安装python-can库 (`pip install python-can`)
3. **控制指令下发**：仅在 `--real-can` 模式下可用
4. **HTTP API**：需要安装Flask库 (`pip install flask`)
5. **端口占用**：确保WebSocket端口(8360)和HTTP API端口(8080)未被占用
6. **按 Ctrl+C 停止程序**

## RK3588 Ubuntu 部署（systemd）

本项目提供 `rk3588-control-platform.service` 与 `can0.service`，用于在 RK3588 Ubuntu 上以 systemd 方式开机自启。

### 1) 安装 service 文件

```bash
sudo cp ./can0.service /etc/systemd/system/can0.service
sudo cp ./rk3588-control-platform.service /etc/systemd/system/rk3588-control-platform.service
```

### 2) 配置参数（推荐）

复制示例环境文件并修改：

```bash
sudo cp ./rk3588-control-platform.env.example /etc/rk3588-control-platform.env
sudo nano /etc/rk3588-control-platform.env
```

你可以在 `RKCP_ARGS` 中配置"一键拉起全部服务"的参数（真实CAN + HTTP/WebSocket + ROS2 Bridge）。

注意：视频推流服务（`realsense_rtmp_push.py`）需要单独启动，如需开机自启，建议单独配置 systemd 服务。

### 3) 修改 service 文件中的路径与用户

编辑 `/etc/systemd/system/rk3588-control-platform.service`：
- 把 `User=your_username` 改为实际用户名
- 把 `WorkingDirectory=/home/cat/scripts/rk3588_control_platform` 确认无误（如你的实际路径不同再修改）

### 4) 启用并启动

```bash
sudo systemctl daemon-reload
sudo systemctl enable can0 rk3588-control-platform
sudo systemctl start can0 rk3588-control-platform
```

### 5) 查看日志

```bash
sudo journalctl -u rk3588-control-platform -f
```

## 控制协议说明

系统支持两个控制协议的下发：

1. **chassis_control_command** (0x18C4D2D0) - 底盘控制指令
   - 目标档位（disable/P档/R档/N档/D档）
   - 目标速度（0-65.535 m/s）
   - 目标转向角（-327.68 到 +327.67 度）
   - 目标制动（0-100%）

2. **chassis_io_command** (0x18C4D7D0) - 底盘IO控制指令
   - I/O控制使能
   - 转向灯开关（全关/左转向/右转向）
   - 示廓灯开关
   - 充电强制上电标志位

控制指令通过HTTP POST接口下发，系统会自动：
- 验证参数范围
- 编码为CAN字节流
- 计算BCC校验
- 管理Alive Counter
- 发送到CAN总线

## 扩展协议的方法

### 背景说明

当需要添加新的CAN协议时，如果已有Excel格式的协议定义文件（如 `docs/` 目录下的 `.xlsx` 文件），可以通过自动化脚本将Excel文件转换为 `can_parser/protocols.json` 格式，避免手动编写JSON配置。

### Excel文件格式要求

Excel协议定义文件需要遵循以下格式：

1. **第0行（协议基本信息）**：
   - 列0: 协议名称（如 `rr_wheel_fb`）
   - 列1: CAN ID（如 `0x18C4D8EF`）
   - 列2: 通信周期（如 `10`，单位：毫秒）
   - 列3: 数据长度（如 `8`，单位：字节）

2. **第1行**：空行（可选）

3. **第2行（表头）**：
   - 列0: 信号描述
   - 列1: 排列格式（通常为 `Intel`）
   - 列2: 起始字节
   - 列3: 起始位
   - 列4: 信号长度
   - 列5: 数据类型（`Unsigned` 或 `signed`）
   - 列6: 精度（如 `0.001`）
   - 列7: 偏移量（通常为 `0`）
   - 列8: 单位（如 `m/s`、`V`、`A` 等）
   - 列9: 信号值描述

4. **第3行开始**：字段定义数据

### 自动转换方法

#### 方法1: 使用Python脚本（推荐）

创建一个Python脚本来自动读取Excel文件并更新 `protocols.json`：

```python
"""
生成 protocols.json 文件
从 Excel 文件中提取协议信息并转换为 JSON 格式
"""
import pandas as pd
import json
from pathlib import Path

def parse_excel_to_protocol(excel_path):
    """解析Excel文件并转换为协议格式"""
    df = pd.read_excel(excel_path, sheet_name=0)
    
    # 获取协议基本信息（第0行）
    protocol_name = str(df.iloc[0, 0]).strip() if pd.notna(df.iloc[0, 0]) else ""
    can_id = str(df.iloc[0, 1]).strip() if pd.notna(df.iloc[0, 1]) else ""
    period_ms = str(df.iloc[0, 2]).strip() if pd.notna(df.iloc[0, 2]) else ""
    data_length = str(df.iloc[0, 3]).strip() if pd.notna(df.iloc[0, 3]) else ""
    
    # 添加表头行
    fields = [{
        "field_name": "信号描述",
        "byte_order": "排列格式",
        "start_byte": "起始字节",
        "start_bit": "起始位",
        "signal_length": "信号长度",
        "data_type": "数据类型",
        "resolution": "精度",
        "offset": "偏移量",
        "unit": "单位",
        "description": "信号值描述"
    }]
    
    # 从第3行开始读取字段数据
    for idx in range(3, len(df)):
        row = df.iloc[idx]
        if pd.isna(row.iloc[0]) or str(row.iloc[0]).strip() == "":
            continue
        
        field = {
            "field_name": str(row.iloc[0]).strip() if pd.notna(row.iloc[0]) else "",
            "byte_order": str(row.iloc[1]).strip() if pd.notna(row.iloc[1]) else "Intel",
            "start_byte": str(int(row.iloc[2])) if pd.notna(row.iloc[2]) else "0",
            "start_bit": str(int(row.iloc[3])) if pd.notna(row.iloc[3]) else "0",
            "signal_length": str(int(row.iloc[4])) if pd.notna(row.iloc[4]) else "0",
            "data_type": str(row.iloc[5]).strip() if pd.notna(row.iloc[5]) else "Unsigned",
            "resolution": str(row.iloc[6]).strip() if pd.notna(row.iloc[6]) else "1",
            "offset": str(int(row.iloc[7])) if pd.notna(row.iloc[7]) else "0",
            "unit": str(row.iloc[8]).strip() if pd.notna(row.iloc[8]) else "",
            "description": str(row.iloc[9]).strip().replace('\n', '\\n') if pd.notna(row.iloc[9]) else ""
        }
        fields.append(field)
    
    return {
        "protocol_name": protocol_name,
        "can_id": can_id,
        "period_ms": period_ms,
        "data_length_bytes": data_length,
        "fields": fields
    }

# 协议文件映射（Excel文件名 -> JSON中的协议键名）
protocol_mapping = {
    "右后轮信息反馈.xlsx": "right_rear_wheel_feedback",
    "地盘IO控制指令.xlsx": "chassis_io_command",
    "左后轮信息反馈.xlsx": "left_rear_wheel_feedback",
    "底盘IO口状态反馈.xlsx": "chassis_io_status_feedback",
    "底盘控制反馈指令.xlsx": "chassis_control_feedback",
    "底盘控制指令.xlsx": "chassis_control_command",
    "底盘里程计反馈.xlsx": "chassis_odometer_feedback",
    "车辆故障状态反馈.xlsx": "vehicle_fault_status_feedback"
}

# 读取现有的 protocols.json
protocols_file = Path("can_parser/protocols.json")
with open(protocols_file, 'r', encoding='utf-8') as f:
    protocols = json.load(f)

# 读取并添加新协议
docs_dir = Path("docs")
for excel_file, protocol_key in protocol_mapping.items():
    excel_path = docs_dir / excel_file
    if excel_path.exists():
        protocol_data = parse_excel_to_protocol(excel_path)
        if protocol_data:
            protocols[protocol_key] = protocol_data
            print(f"✓ 已添加协议: {protocol_key} (CAN ID: {protocol_data['can_id']})")

# 保存更新后的 protocols.json
with open(protocols_file, 'w', encoding='utf-8') as f:
    json.dump(protocols, f, ensure_ascii=False, indent=2)

print("✓ 已更新 protocols.json 文件")
```

#### 方法2: 手动编辑 protocols.json

如果Excel文件格式不符合要求，可以手动编辑 `can_parser/protocols.json` 文件，参考现有协议的格式：

```json
{
  "protocol_key_name": {
    "protocol_name": "协议名称",
    "can_id": "0x18C4D8EF",
    "period_ms": "10",
    "data_length_bytes": "8",
    "fields": [
      {
        "field_name": "信号描述",
        "byte_order": "排列格式",
        "start_byte": "起始字节",
        "start_bit": "起始位",
        "signal_length": "信号长度",
        "data_type": "数据类型",
        "resolution": "精度",
        "offset": "偏移量",
        "unit": "单位",
        "description": "信号值描述"
      },
      {
        "field_name": "字段名称",
        "byte_order": "Intel",
        "start_byte": "0",
        "start_bit": "0",
        "signal_length": "16",
        "data_type": "signed",
        "resolution": "0.001",
        "offset": "0",
        "unit": "m/s",
        "description": "字段描述"
      }
    ]
  }
}
```

### 验证协议准确性

添加协议后，建议进行以下验证：

#### 1. JSON格式验证

```bash
python -c "import json; json.load(open('can_parser/protocols.json', 'r', encoding='utf-8')); print('✓ JSON格式正确')"
```

#### 2. 协议解析器加载验证

```python
from can_parser.can_parser import CanProtocolParser

parser = CanProtocolParser('can_parser/protocols.json')
print(f"✓ 协议解析器加载成功，共 {len(parser.protocols)} 个协议")
```

#### 3. 与Excel文件对比验证

创建验证脚本，对比JSON和Excel文件：

```python
import pandas as pd
import json

# 读取Excel和JSON
excel_data = pd.read_excel("docs/协议文件.xlsx")
with open("can_parser/protocols.json", 'r', encoding='utf-8') as f:
    json_data = json.load(f)

# 对比CAN ID、周期、字段数量等关键信息
# 确保所有字段的起始字节、起始位、信号长度、数据类型、精度等匹配
```

### 已支持的协议列表

当前 `protocols.json` 中已包含以下协议：

| 协议键名 | CAN ID | 周期 | 字段数 | 说明 |
|---------|--------|------|--------|------|
| battery_bms_status | 0x18C4E2EF | 100ms | 19 | 电池BMS标志状态反馈 |
| battery_bms_info | 0x18C4E1EF | 100ms | 5 | 电池BMS信息反馈 |
| right_rear_wheel_feedback | 0x18C4D8EF | 10ms | 4 | 右后轮信息反馈 |
| chassis_io_command | 0x18C4D7D0 | 50ms | 6 | 底盘IO控制指令 |
| left_rear_wheel_feedback | 0x18C4D7EF | 10ms | 4 | 左后轮信息反馈 |
| chassis_io_status_feedback | 0x18C4DAEF | 50ms | 9 | 底盘IO口状态反馈 |
| chassis_control_feedback | 0x18C4D2EF | 10ms | 7 | 底盘控制反馈指令 |
| chassis_control_command | 0x18C4D2D0 | 10ms | 6 | 底盘控制指令 |
| chassis_odometer_feedback | 0x18C4DEEF | 10ms | 1 | 底盘里程计反馈 |
| vehicle_fault_status_feedback | 0x18C4EAEF | 10ms | 31 | 车辆故障状态反馈 |

### 注意事项

1. **Excel文件格式**：确保Excel文件严格按照上述格式要求，否则可能导致解析失败
2. **协议键名**：协议键名（JSON中的key）应使用英文，采用下划线命名法（snake_case）
3. **CAN ID格式**：CAN ID必须使用十六进制格式，如 `0x18C4D8EF`
4. **数据类型**：数据类型必须为 `Unsigned` 或 `signed`（注意大小写）
5. **字段顺序**：字段必须按照起始字节和起始位排序
6. **表头行**：第一个字段必须是表头行，包含字段说明
7. **验证**：添加协议后务必进行验证，确保解析器能正确加载和使用
8. **备份**：修改 `protocols.json` 前建议先备份原文件

### 操作示例

以下是一次完整的协议扩展操作示例：

**用户指令**：
> 读取当前工程，了解一下目录结构。然后完善其他*.xlsx文件在@can_parser/protocols.json中的结构。

**操作流程**：
1. 读取所有Excel协议文件（位于 `docs/` 目录）
2. 解析Excel文件，提取协议基本信息（CAN ID、周期、数据长度）和字段定义
3. 将Excel数据转换为JSON格式，添加到 `protocols.json`
4. 验证生成的JSON文件格式正确性
5. 对比Excel和JSON文件，确保所有字段信息准确无误
6. 验证协议解析器能正确加载所有协议

**验证结果**：
- ✓ 所有8个新协议成功添加
- ✓ 所有协议的CAN ID、周期、数据长度与Excel文件一致
- ✓ 所有字段的起始字节、起始位、信号长度、数据类型、精度等完全匹配
- ✓ 协议解析器成功加载所有10个协议（2个原有 + 8个新增）
- ✓ JSON格式验证通过，可以正常使用

通过以上方法，可以快速、准确地扩展CAN协议支持，提高开发效率。

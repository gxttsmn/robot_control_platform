# HTTP API 服务

HTTP API服务提供RESTful接口获取CAN协议数据和下发控制指令。

## 独立启动HTTP API服务（用于调试）

### 方式1: 使用独立测试脚本（推荐）

```bash
# 启动HTTP API服务（不带测试数据）
python http_api/test_api.py

# 启动HTTP API服务并加载测试数据
python http_api/test_api.py --load-test-data

# 自定义端口
python http_api/test_api.py --port 9000 --load-test-data
```

### 方式2: 在主程序中禁用其他服务

```bash
# 禁用WebSocket，只启用HTTP API
python main.py --disable-http-api  # 这个参数名可能不对，应该是启用HTTP API

# 实际上，HTTP API默认是启用的，所以只需要：
python main.py
# 然后只使用HTTP API接口，不使用WebSocket
```

## API接口

### GET接口（数据查询）

#### 1. 获取 battery_bms_status 数据

```bash
curl http://localhost:8080/api/battery_bms_status
```

**响应示例：**
```json
{
  "timestamp": "2025-12-09T10:00:00.000000",
  "source": "can_protocol",
  "message_type": "battery_bms_status",
  "data": {
    "soc": 85,
    "protection_flags": {...},
    "charge_state": "未充电",
    ...
  },
  "metadata": {
    "can_id": "0x18c4e2ef",
    "raw_data": [...]
  }
}
```

#### 2. 获取 battery_bms_info 数据

```bash
curl http://localhost:8080/api/battery_bms_info
```

#### 3. 获取所有数据

```bash
curl http://localhost:8080/api/all
```

**响应示例：**
```json
{
  "success": true,
  "message": "获取所有数据成功",
  "data": {
    "battery_bms_status": {...},
    "battery_bms_info": {...},
    "right_rear_wheel_feedback": {...},
    ...
  }
}
```

#### 4. 健康检查

```bash
curl http://localhost:8080/api/health
```

#### 5. API文档

```bash
curl http://localhost:8080/
```

### POST接口（控制指令下发）

**注意**：控制指令下发功能仅在**实际CAN模式**下可用（`--real-can`参数）。

#### 1. 下发底盘控制指令

**接口**: `POST /api/chassis_control_command`

**请求示例：**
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

**请求参数说明：**

| 参数 | 类型 | 必填 | 范围/选项 | 说明 |
|------|------|------|-----------|------|
| `target_gear` | string/int | 否 | "disable"/"P档"/"R档"/"N档"/"D档" 或 0-4 | 目标档位 |
| `target_speed` | float | 否 | 0-65.535 | 目标速度 (m/s) |
| `target_steering_angle` | float | 否 | -327.68 到 +327.67 | 目标转向角 (度) |
| `target_brake` | int | 否 | 0-100 | 目标制动 (%) |

**响应示例：**
```json
{
  "success": true,
  "message": "控制指令已下发",
  "can_id": "0x18c4d2d0",
  "sent_data": [4, 93, 192, 0, 0, 0, 0, 123],
  "alive_counter": 5
}
```

**错误响应示例：**
```json
{
  "success": false,
  "error": "速度超出范围 (0-65.535 m/s)",
  "message": "Speed out of range: 100.0"
}
```

#### 2. 下发底盘IO控制指令

**接口**: `POST /api/chassis_io_command`

**请求示例：**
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

**请求参数说明：**

| 参数 | 类型 | 必填 | 范围/选项 | 说明 |
|------|------|------|-----------|------|
| `io_enable` | boolean | 否 | true/false | I/O控制使能 |
| `turn_signal` | string/int | 否 | "全关"/"左转向"/"右转向" 或 0-2 | 转向灯开关 |
| `contour_light` | boolean | 否 | true/false | 示廓灯开关 |
| `force_power` | boolean | 否 | true/false | 充电强制上电标志位 |

**响应示例：**
```json
{
  "success": true,
  "message": "IO控制指令已下发",
  "can_id": "0x18c4d7d0",
  "sent_data": [1, 0, 0, 0, 0, 1, 0, 123],
  "alive_counter": 3
}
```

**错误响应示例：**
```json
{
  "success": false,
  "error": "编码器或发送器未初始化",
  "message": "Encoder or sender not initialized"
}
```

**注意**：如果系统运行在模拟器模式下，会返回此错误。

## 测试脚本参数

```bash
python http_api/test_api.py [选项]

选项:
  --host TEXT           HTTP API服务器监听地址 (默认: 0.0.0.0)
  --port INT           HTTP API服务器监听端口 (默认: 8080)
  --load-test-data     加载测试数据到数据存储
  -h, --help           显示帮助信息
```

## 使用示例

### 1. 启动服务并加载测试数据

```bash
python http_api/test_api.py --load-test-data
```

### 2. 在浏览器中访问

打开浏览器访问：
- http://localhost:8080/ - 查看API文档
- http://localhost:8080/api/battery_bms_status - 获取状态数据
- http://localhost:8080/api/battery_bms_info - 获取信息数据

### 3. 使用curl测试

```bash
# 获取状态数据
curl http://localhost:8080/api/battery_bms_status | python -m json.tool

# 获取信息数据
curl http://localhost:8080/api/battery_bms_info | python -m json.tool

# 健康检查
curl http://localhost:8080/api/health
```

### 4. 使用Python requests库测试

```python
import requests

# 获取battery_bms_status数据
response = requests.get('http://localhost:8080/api/battery_bms_status')
print(response.json())

# 获取battery_bms_info数据
response = requests.get('http://localhost:8080/api/battery_bms_info')
print(response.json())

# 下发底盘控制指令
response = requests.post(
    'http://localhost:8080/api/chassis_control_command',
    json={
        "target_gear": "D档",
        "target_speed": 1.5,
        "target_steering_angle": 15.0,
        "target_brake": 0
    }
)
print(response.json())

# 下发IO控制指令
response = requests.post(
    'http://localhost:8080/api/chassis_io_command',
    json={
        "io_enable": True,
        "turn_signal": "左转向",
        "contour_light": True,
        "force_power": False
    }
)
print(response.json())
```

## 注意事项

### GET接口
1. 如果数据存储中没有数据，API会返回200状态码，但data字段为null
2. 使用 `--load-test-data` 参数可以加载测试数据用于调试
3. HTTP API服务默认监听所有网络接口（0.0.0.0），可以通过 `--host` 参数修改
4. 确保已安装Flask库：`pip install flask`

### POST接口（控制指令下发）
1. **仅在实际CAN模式下可用**：必须使用 `--real-can` 参数启动主程序
2. **需要python-can库**：`pip install python-can`
3. **参数验证**：系统会自动验证参数范围，超出范围会返回错误
4. **BCC校验**：系统自动计算并添加BCC校验
5. **Alive Counter**：系统自动管理Alive Counter（0-15循环）
6. **线程安全**：发送操作是线程安全的，支持并发请求
7. **错误处理**：如果CAN总线未连接或发送失败，会返回相应的错误信息

### 常见错误

#### 1. "编码器或发送器未初始化"
- **原因**：系统运行在模拟器模式下
- **解决**：使用 `--real-can` 参数启动主程序

#### 2. "CAN总线未初始化，无法发送消息"
- **原因**：CAN总线对象未正确初始化
- **解决**：检查CAN接口是否正确连接，确保使用实际CAN模式

#### 3. "参数超出范围"
- **原因**：请求参数超出允许范围
- **解决**：检查参数值是否在允许范围内（见上表）

#### 4. "编码失败"
- **原因**：协议编码过程中出错
- **解决**：检查协议定义文件是否正确，字段值是否合法


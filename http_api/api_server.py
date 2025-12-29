"""
HTTP API服务器
提供RESTful API接口获取CAN协议数据和发送控制指令
"""
from flask import Flask, jsonify, request
from typing import Optional, Dict, Any, Tuple
import threading
import time

# 尝试导入flask-cors，如果没有则使用手动CORS头
try:
    from flask_cors import CORS
    CORS_AVAILABLE = True
except ImportError:
    CORS_AVAILABLE = False
    print("注意: flask-cors未安装，将使用手动CORS头。建议安装: pip install flask-cors")


class APIServer:
    """HTTP API服务器"""
    
    def __init__(self, host: str = "0.0.0.0", port: int = 8080, data_store=None, 
                 encoder=None, sender=None):
        """
        初始化API服务器
        
        Args:
            host: 服务器监听地址
            port: 服务器监听端口
            data_store: 数据存储对象（DataStore实例）
            encoder: CAN协议编码器（CanProtocolEncoder实例）
            sender: CAN发送器（CANSender实例）
        """
        self.host = host
        self.port = port
        self.data_store = data_store
        self.encoder = encoder
        self.sender = sender
        self.app = Flask(__name__)
        self.server_thread: Optional[threading.Thread] = None
        self.running = False
        
        # 控制状态管理（方案A：混合模式 - 单次触发 + 周期性保持）
        self.chassis_state: Dict[str, Any] = {
            "target_gear": None,
            "target_speed": None,
            "target_steering_angle": None,
            "target_brake": None
        }
        self.io_state: Dict[str, Any] = {
            "io_enable": None,
            "turn_signal": None,
            "contour_light": None,
            "force_power": None
        }
        self.chassis_periodic_active = False
        self.io_periodic_active = False
        self.chassis_timer: Optional[threading.Timer] = None
        self.io_timer: Optional[threading.Timer] = None
        self.control_lock = threading.Lock()  # 保护状态更新的锁
        
        # 从协议定义中获取发送周期
        self._load_periods()
        
        # 配置CORS支持
        self._setup_cors()
        
        # 注册路由
        self._register_routes()
    
    def _setup_cors(self):
        """配置CORS支持（与 status_control_server.py 保持一致）"""
        # 允许的来源（与 status_control_server.py 保持一致）
        allowed_origin = "http://evaluation.rceid.com:8184"
        
        if CORS_AVAILABLE:
            # 使用flask-cors库（推荐方式）
            # 配置所有路由都支持CORS
            CORS(self.app, resources={
                r"/*": {  # 匹配所有路径
                    "origins": [allowed_origin],  # 与 status_control_server.py 保持一致
                    "methods": ["*"],  # 允许所有方法（与 status_control_server.py 保持一致）
                    "allow_headers": ["*"],  # 允许所有头部（与 status_control_server.py 保持一致）
                    "supports_credentials": True  # 允许凭证（与 status_control_server.py 保持一致）
                }
            })
        else:
            # 手动添加CORS头（兼容模式，当flask-cors未安装时）
            @self.app.after_request
            def after_request(response):
                # 为所有响应添加CORS头（与 status_control_server.py 保持一致）
                response.headers.add('Access-Control-Allow-Origin', allowed_origin)
                response.headers.add('Access-Control-Allow-Headers', '*')
                response.headers.add('Access-Control-Allow-Methods', '*')
                response.headers.add('Access-Control-Allow-Credentials', 'true')
                response.headers.add('Access-Control-Max-Age', '3600')  # 预检请求缓存时间
                return response
            
            # 处理OPTIONS预检请求
            @self.app.before_request
            def handle_preflight():
                from flask import request
                if request.method == "OPTIONS":
                    # 直接返回OPTIONS响应，不继续处理
                    response = jsonify({})
                    response.headers.add('Access-Control-Allow-Origin', allowed_origin)
                    response.headers.add('Access-Control-Allow-Headers', '*')
                    response.headers.add('Access-Control-Allow-Methods', '*')
                    response.headers.add('Access-Control-Allow-Credentials', 'true')
                    response.headers.add('Access-Control-Max-Age', '3600')
                    return response
    
    def _load_periods(self):
        """从协议定义中加载发送周期"""
        try:
            if self.encoder and hasattr(self.encoder, 'protocols'):
                chassis_protocol = self.encoder.protocols.get("chassis_control_command", {})
                io_protocol = self.encoder.protocols.get("chassis_io_command", {})
                self.chassis_period_ms = float(chassis_protocol.get("period_ms", 10)) / 1000.0  # 转换为秒
                self.io_period_ms = float(io_protocol.get("period_ms", 50)) / 1000.0  # 转换为秒
            else:
                # 默认值（如果无法加载协议）
                self.chassis_period_ms = 0.01  # 10ms
                self.io_period_ms = 0.05  # 50ms
        except Exception as e:
            print(f"⚠ 加载协议周期失败，使用默认值: {e}")
            self.chassis_period_ms = 0.01
            self.io_period_ms = 0.05
    
    def _update_chassis_state(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        """
        更新底盘控制状态（线程安全）
        
        Args:
            updates: 要更新的字段字典
        
        Returns:
            更新后的完整状态
        """
        with self.control_lock:
            for key, value in updates.items():
                if key in self.chassis_state:
                    self.chassis_state[key] = value
            return self.chassis_state.copy()
    
    def _update_io_state(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        """
        更新IO控制状态（线程安全）
        
        Args:
            updates: 要更新的字段字典
        
        Returns:
            更新后的完整状态
        """
        with self.control_lock:
            for key, value in updates.items():
                if key in self.io_state:
                    self.io_state[key] = value
            return self.io_state.copy()
    
    def _send_chassis_command_once(self, field_values: Dict[str, str]) -> Tuple[bool, Optional[int], Optional[bytes], Optional[int]]:
        """
        发送一次底盘控制指令
        
        Args:
            field_values: 字段值字典
        
        Returns:
            (success, can_id, encoded_data, alive_counter)
        """
        if self.encoder is None or self.sender is None:
            return False, None, None, None
        
        protocol_name = "chassis_control_command"
        alive_counter = self.sender.get_alive_counter(protocol_name)
        
        can_id = self.encoder.get_can_id(protocol_name)
        if can_id is None:
            return False, None, None, None
        
        encoded_data = self.encoder.encode(protocol_name, field_values, alive_counter)
        if encoded_data is None:
            return False, None, None, None
        
        success = self.sender.send_message(can_id, encoded_data)
        return success, can_id, encoded_data, alive_counter
    
    def _send_io_command_once(self, field_values: Dict[str, Any]) -> Tuple[bool, Optional[int], Optional[bytes], Optional[int]]:
        """
        发送一次IO控制指令
        
        Args:
            field_values: 字段值字典
        
        Returns:
            (success, can_id, encoded_data, alive_counter)
        """
        if self.encoder is None or self.sender is None:
            return False, None, None, None
        
        protocol_name = "chassis_io_command"
        alive_counter = self.sender.get_alive_counter(protocol_name)
        
        can_id = self.encoder.get_can_id(protocol_name)
        if can_id is None:
            return False, None, None, None
        
        encoded_data = self.encoder.encode(protocol_name, field_values, alive_counter)
        if encoded_data is None:
            return False, None, None, None
        
        success = self.sender.send_message(can_id, encoded_data)
        return success, can_id, encoded_data, alive_counter
    
    def _periodic_chassis_send_worker(self):
        """
        周期性发送底盘控制指令的工作函数
        """
        if not self.chassis_periodic_active:
            return
        
        try:
            # 获取当前状态（线程安全）
            with self.control_lock:
                current_state = self.chassis_state.copy()
            
            # 构建字段值字典（只包含非None的字段）
            field_values = {}
            if current_state["target_gear"] is not None:
                field_values["目标挡位"] = current_state["target_gear"]
            if current_state["target_speed"] is not None:
                field_values["目标车体速度"] = current_state["target_speed"]
            if current_state["target_steering_angle"] is not None:
                field_values["目标车体转向角"] = current_state["target_steering_angle"]
            if current_state["target_brake"] is not None:
                field_values["目标车辆制动"] = current_state["target_brake"]
            
            # 如果有有效字段，发送指令
            if field_values:
                success, can_id, encoded_data, alive_counter = self._send_chassis_command_once(field_values)
                if not success:
                    print(f"⚠ 周期性发送底盘控制指令失败")
            
            # 如果仍然激活，安排下一次发送
            if self.chassis_periodic_active:
                self.chassis_timer = threading.Timer(self.chassis_period_ms, self._periodic_chassis_send_worker)
                self.chassis_timer.daemon = True
                self.chassis_timer.start()
        except Exception as e:
            print(f"✗ 周期性发送底盘控制指令出错: {e}")
            import traceback
            traceback.print_exc()
    
    def _periodic_io_send_worker(self):
        """
        周期性发送IO控制指令的工作函数
        """
        if not self.io_periodic_active:
            return
        
        try:
            # 获取当前状态（线程安全）
            with self.control_lock:
                current_state = self.io_state.copy()
            
            # 构建字段值字典（只包含非None的字段）
            field_values = {}
            if current_state["io_enable"] is not None:
                field_values["I/O 控制使能"] = 1 if current_state["io_enable"] else 0
            if current_state["turn_signal"] is not None:
                field_values["转向灯开关"] = current_state["turn_signal"]
            if current_state["contour_light"] is not None:
                field_values["示廓灯灯开关"] = 1 if current_state["contour_light"] else 0
            if current_state["force_power"] is not None:
                field_values["充电强制上电标志位"] = 1 if current_state["force_power"] else 0
            
            # 如果有有效字段，发送指令
            if field_values:
                success, can_id, encoded_data, alive_counter = self._send_io_command_once(field_values)
                if not success:
                    print(f"⚠ 周期性发送IO控制指令失败")
            
            # 如果仍然激活，安排下一次发送
            if self.io_periodic_active:
                self.io_timer = threading.Timer(self.io_period_ms, self._periodic_io_send_worker)
                self.io_timer.daemon = True
                self.io_timer.start()
        except Exception as e:
            print(f"✗ 周期性发送IO控制指令出错: {e}")
            import traceback
            traceback.print_exc()
    
    def _start_periodic_chassis_send(self):
        """启动底盘控制指令的周期性发送"""
        with self.control_lock:
            if not self.chassis_periodic_active:
                self.chassis_periodic_active = True
                # 立即启动第一次发送
                self.chassis_timer = threading.Timer(self.chassis_period_ms, self._periodic_chassis_send_worker)
                self.chassis_timer.daemon = True
                self.chassis_timer.start()
                print(f"✓ 已启动底盘控制指令周期性发送（周期: {self.chassis_period_ms*1000:.1f}ms）")
    
    def _start_periodic_io_send(self):
        """启动IO控制指令的周期性发送"""
        with self.control_lock:
            if not self.io_periodic_active:
                self.io_periodic_active = True
                # 立即启动第一次发送
                self.io_timer = threading.Timer(self.io_period_ms, self._periodic_io_send_worker)
                self.io_timer.daemon = True
                self.io_timer.start()
                print(f"✓ 已启动IO控制指令周期性发送（周期: {self.io_period_ms*1000:.1f}ms）")
    
    def _stop_periodic_chassis_send(self):
        """停止底盘控制指令的周期性发送"""
        with self.control_lock:
            if self.chassis_periodic_active:
                self.chassis_periodic_active = False
                if self.chassis_timer:
                    self.chassis_timer.cancel()
                    self.chassis_timer = None
                print("✓ 已停止底盘控制指令周期性发送")
    
    def _stop_periodic_io_send(self):
        """停止IO控制指令的周期性发送"""
        with self.control_lock:
            if self.io_periodic_active:
                self.io_periodic_active = False
                if self.io_timer:
                    self.io_timer.cancel()
                    self.io_timer = None
                print("✓ 已停止IO控制指令周期性发送")
    
    def _register_routes(self):
        """注册API路由"""
        
        @self.app.route('/api/battery_bms_status', methods=['GET'])
        def get_bms_status():
            """
            获取battery_bms_status协议数据
            
            Returns:
                JSON格式的数据，格式与WebSocket推送的数据格式一致
            """
            if self.data_store is None:
                return jsonify({
                    "timestamp": None,
                    "source": "can_protocol",
                    "message_type": "battery_bms_status",
                    "data": None,
                    "metadata": {
                        "error": "数据存储未初始化",
                        "message": "Data store not initialized"
                    }
                }), 500
            
            stored_data = self.data_store.get_bms_status()
            
            if stored_data is None:
                return jsonify({
                    "timestamp": None,
                    "source": "can_protocol",
                    "message_type": "battery_bms_status",
                    "data": None,
                    "metadata": {
                        "error": "数据不可用",
                        "message": "battery_bms_status data not available"
                    }
                }), 200  # 返回200而不是404，保持格式一致
            
            # 返回与WebSocket格式一致的数据结构（已经是完整格式）
            return jsonify(stored_data), 200
        
        @self.app.route('/api/battery_bms_info', methods=['GET'])
        def get_bms_info():
            """
            获取battery_bms_info协议数据
            
            Returns:
                JSON格式的数据，格式与WebSocket推送的数据格式一致
            """
            if self.data_store is None:
                return jsonify({
                    "timestamp": None,
                    "source": "can_protocol",
                    "message_type": "battery_bms_info",
                    "data": None,
                    "metadata": {
                        "error": "数据存储未初始化",
                        "message": "Data store not initialized"
                    }
                }), 500
            
            stored_data = self.data_store.get_bms_info()
            
            if stored_data is None:
                return jsonify({
                    "timestamp": None,
                    "source": "can_protocol",
                    "message_type": "battery_bms_info",
                    "data": None,
                    "metadata": {
                        "error": "数据不可用",
                        "message": "battery_bms_info data not available"
                    }
                }), 200  # 返回200而不是404，保持格式一致
            
            # 返回与WebSocket格式一致的数据结构（已经是完整格式）
            return jsonify(stored_data), 200
        
        @self.app.route('/api/all', methods=['GET'])
        def get_all_data():
            """
            获取所有协议数据
            
            Returns:
                JSON格式的所有数据
            """
            if self.data_store is None:
                return jsonify({
                    "error": "数据存储未初始化",
                    "message": "Data store not initialized"
                }), 500
            
            data = self.data_store.get_all_data()
            
            return jsonify({
                "success": True,
                "message": "获取所有数据成功",
                "data": data
            }), 200
        
        @self.app.route('/api/health', methods=['GET'])
        def health_check():
            """
            健康检查接口
            
            Returns:
                服务状态
            """
            # 检查CAN发送器状态
            can_sender_status = "unknown"
            can_sender_available = False
            if self.sender:
                can_sender_available = self.sender.is_available()
                can_sender_status = "available" if can_sender_available else "unavailable (bus not initialized)"
            
            return jsonify({
                "status": "healthy",
                "service": "CAN Data Bridge API",
                "data_store_available": self.data_store is not None,
                "can_sender_status": can_sender_status,
                "can_sender_available": can_sender_available
            }), 200
        
        @self.app.route('/api/chassis_control_command', methods=['POST'])
        def send_chassis_control_command():
            """
            下发底盘控制指令
            
            Request Body (JSON):
            {
                "target_gear": "D档",  // 可选: "disable", "P档", "R档", "N档", "D档" 或 0-4
                "target_speed": 1.5,   // 可选: 0-65.535 m/s
                "target_steering_angle": 15.0,  // 可选: -327.68 到 +327.67 度
                "target_brake": 0      // 可选: 0-100 (%)
            }
            
            Returns:
                JSON格式的响应
            """
            if self.encoder is None or self.sender is None:
                return jsonify({
                    "success": False,
                    "error": "编码器或发送器未初始化",
                    "message": "Encoder or sender not initialized"
                }), 500
            
            if not request.is_json:
                return jsonify({
                    "success": False,
                    "error": "请求必须是JSON格式",
                    "message": "Request must be JSON"
                }), 400
            
            try:
                data = request.get_json()
                
                # 参数验证和转换，同时更新状态
                state_updates = {}
                field_values = {}
                
                # 目标档位
                if "target_gear" in data:
                    gear = data["target_gear"]
                    if isinstance(gear, int) and 0 <= gear <= 4:
                        gear_map = {0: "disable", 1: "P档", 2: "R档", 3: "N档", 4: "D档"}
                        gear_str = gear_map[gear]
                        state_updates["target_gear"] = gear_str
                        field_values["目标挡位"] = gear_str
                    elif isinstance(gear, str):
                        state_updates["target_gear"] = gear
                        field_values["目标挡位"] = gear
                    else:
                        return jsonify({
                            "success": False,
                            "error": "无效的档位值",
                            "message": f"Invalid gear value: {gear}"
                        }), 400
                
                # 目标速度
                if "target_speed" in data:
                    speed = float(data["target_speed"])
                    if speed < 0 or speed > 65.535:
                        return jsonify({
                            "success": False,
                            "error": "速度超出范围 (0-65.535 m/s)",
                            "message": f"Speed out of range: {speed}"
                        }), 400
                    state_updates["target_speed"] = speed
                    field_values["目标车体速度"] = speed
                
                # 目标转向角
                if "target_steering_angle" in data:
                    angle = float(data["target_steering_angle"])
                    if angle < -327.68 or angle > 327.67:
                        return jsonify({
                            "success": False,
                            "error": "转向角超出范围 (-327.68 到 +327.67 度)",
                            "message": f"Steering angle out of range: {angle}"
                        }), 400
                    state_updates["target_steering_angle"] = angle
                    field_values["目标车体转向角"] = angle
                
                # 目标制动
                if "target_brake" in data:
                    brake = int(data["target_brake"])
                    if brake < 0 or brake > 100:
                        return jsonify({
                            "success": False,
                            "error": "制动力超出范围 (0-100%)",
                            "message": f"Brake out of range: {brake}"
                        }), 400
                    state_updates["target_brake"] = brake
                    field_values["目标车辆制动"] = brake
                
                # 更新状态（方案A：混合模式）
                if state_updates:
                    self._update_chassis_state(state_updates)
                
                # 立即发送一次（单次触发）
                success, can_id, encoded_data, alive_counter = self._send_chassis_command_once(field_values)
                if not success:
                    return jsonify({
                        "success": False,
                        "error": "CAN发送失败",
                        "message": "CAN send failed"
                    }), 500
                
                # 启动周期性发送（周期性保持）
                if field_values:
                    self._start_periodic_chassis_send()
                
                return jsonify({
                    "success": True,
                    "message": "控制指令已下发（已启动周期性发送）",
                    "can_id": hex(can_id),
                    "sent_data": list(encoded_data),
                    "alive_counter": alive_counter,
                    "periodic_active": self.chassis_periodic_active
                }), 200
                
            except Exception as e:
                return jsonify({
                    "success": False,
                    "error": "处理请求时出错",
                    "message": str(e)
                }), 500
        
        @self.app.route('/api/chassis_io_command', methods=['POST'])
        def send_chassis_io_command():
            """
            下发底盘IO控制指令
            
            Request Body (JSON):
            {
                "io_enable": true,           // 可选: I/O控制使能 (true/false)
                "turn_signal": "左转向",     // 可选: "全关", "左转向", "右转向" 或 0-2
                "contour_light": true,        // 可选: 示廓灯开关 (true/false)
                "force_power": false         // 可选: 充电强制上电标志位 (true/false)
            }
            
            Returns:
                JSON格式的响应
            """
            if self.encoder is None or self.sender is None:
                return jsonify({
                    "success": False,
                    "error": "编码器或发送器未初始化",
                    "message": "Encoder or sender not initialized"
                }), 500
            
            if not request.is_json:
                return jsonify({
                    "success": False,
                    "error": "请求必须是JSON格式",
                    "message": "Request must be JSON"
                }), 400
            
            try:
                data = request.get_json()
                
                # 参数验证和转换，同时更新状态
                state_updates = {}
                field_values = {}
                
                # I/O控制使能
                if "io_enable" in data:
                    io_enable = bool(data["io_enable"])
                    state_updates["io_enable"] = io_enable
                    field_values["I/O 控制使能"] = 1 if io_enable else 0
                
                # 转向灯开关
                if "turn_signal" in data:
                    turn = data["turn_signal"]
                    if isinstance(turn, int) and 0 <= turn <= 2:
                        turn_map = {0: "全关", 1: "左转向", 2: "右转向"}
                        turn_str = turn_map[turn]
                        state_updates["turn_signal"] = turn_str
                        field_values["转向灯开关"] = turn_str
                    elif isinstance(turn, str):
                        state_updates["turn_signal"] = turn
                        field_values["转向灯开关"] = turn
                    else:
                        return jsonify({
                            "success": False,
                            "error": "无效的转向灯值",
                            "message": f"Invalid turn signal value: {turn}"
                        }), 400
                
                # 示廓灯开关
                if "contour_light" in data:
                    contour_light = bool(data["contour_light"])
                    state_updates["contour_light"] = contour_light
                    field_values["示廓灯灯开关"] = 1 if contour_light else 0
                
                # 充电强制上电标志位
                if "force_power" in data:
                    force_power = bool(data["force_power"])
                    state_updates["force_power"] = force_power
                    field_values["充电强制上电标志位"] = 1 if force_power else 0
                
                # 更新状态（方案A：混合模式）
                if state_updates:
                    self._update_io_state(state_updates)
                
                # 立即发送一次（单次触发）
                success, can_id, encoded_data, alive_counter = self._send_io_command_once(field_values)
                if not success:
                    return jsonify({
                        "success": False,
                        "error": "CAN发送失败",
                        "message": "CAN send failed"
                    }), 500
                
                # 启动周期性发送（周期性保持）
                if field_values:
                    self._start_periodic_io_send()
                
                return jsonify({
                    "success": True,
                    "message": "IO控制指令已下发（已启动周期性发送）",
                    "can_id": hex(can_id),
                    "sent_data": list(encoded_data),
                    "alive_counter": alive_counter,
                    "periodic_active": self.io_periodic_active
                }), 200
                
            except Exception as e:
                return jsonify({
                    "success": False,
                    "error": "处理请求时出错",
                    "message": str(e)
                }), 500
        
        @self.app.route('/api/chassis_control_command/stop', methods=['POST'])
        def stop_chassis_control():
            """
            停止底盘控制指令的周期性发送
            
            Returns:
                JSON格式的响应
            """
            self._stop_periodic_chassis_send()
            # 清空状态（可选，根据需求决定）
            # with self.control_lock:
            #     self.chassis_state = {"target_gear": None, "target_speed": None, 
            #                          "target_steering_angle": None, "target_brake": None}
            
            return jsonify({
                "success": True,
                "message": "已停止底盘控制指令周期性发送"
            }), 200
        
        @self.app.route('/api/chassis_io_command/stop', methods=['POST'])
        def stop_io_control():
            """
            停止IO控制指令的周期性发送
            
            Returns:
                JSON格式的响应
            """
            self._stop_periodic_io_send()
            # 清空状态（可选，根据需求决定）
            # with self.control_lock:
            #     self.io_state = {"io_enable": None, "turn_signal": None, 
            #                      "contour_light": None, "force_power": None}
            
            return jsonify({
                "success": True,
                "message": "已停止IO控制指令周期性发送"
            }), 200
        
        @self.app.route('/api/chassis_control_command/status', methods=['GET'])
        def get_chassis_control_status():
            """
            获取底盘控制状态
            
            Returns:
                JSON格式的当前控制状态
            """
            with self.control_lock:
                return jsonify({
                    "success": True,
                    "state": self.chassis_state.copy(),
                    "periodic_active": self.chassis_periodic_active,
                    "period_ms": self.chassis_period_ms * 1000
                }), 200
        
        @self.app.route('/api/chassis_io_command/status', methods=['GET'])
        def get_io_control_status():
            """
            获取IO控制状态
            
            Returns:
                JSON格式的当前控制状态
            """
            with self.control_lock:
                return jsonify({
                    "success": True,
                    "state": self.io_state.copy(),
                    "periodic_active": self.io_periodic_active,
                    "period_ms": self.io_period_ms * 1000
                }), 200
        
        @self.app.route('/', methods=['GET'])
        def index():
            """
            API根路径，返回API文档
            
            Returns:
                API文档信息
            """
            return jsonify({
                "service": "CAN Data Bridge HTTP API",
                "version": "1.0.0",
                "endpoints": {
                    "/api/battery_bms_status": "GET - 获取battery_bms_status协议数据",
                    "/api/battery_bms_info": "GET - 获取battery_bms_info协议数据",
                    "/api/all": "GET - 获取所有协议数据",
                    "/api/chassis_control_command": "POST - 下发底盘控制指令（单次触发+周期性保持）",
                    "/api/chassis_control_command/stop": "POST - 停止底盘控制指令周期性发送",
                    "/api/chassis_control_command/status": "GET - 获取底盘控制状态",
                    "/api/chassis_io_command": "POST - 下发底盘IO控制指令（单次触发+周期性保持）",
                    "/api/chassis_io_command/stop": "POST - 停止IO控制指令周期性发送",
                    "/api/chassis_io_command/status": "GET - 获取IO控制状态",
                    "/api/health": "GET - 健康检查"
                },
                "example": {
                    "battery_bms_status": "http://localhost:8080/api/battery_bms_status",
                    "battery_bms_info": "http://localhost:8080/api/battery_bms_info",
                    "chassis_control_command": "POST http://localhost:8080/api/chassis_control_command",
                    "chassis_io_command": "POST http://localhost:8080/api/chassis_io_command"
                }
            }), 200
    
    def start(self):
        """启动API服务器（在单独线程中运行）"""
        if self.running:
            print("API服务器已在运行")
            return
        
        def run_server():
            try:
                print(f"正在启动HTTP API服务器: http://{self.host}:{self.port}")
                # 生产环境建议使用gunicorn或uwsgi，这里使用Flask开发服务器
                # 注意：Flask开发服务器不适合生产环境，建议使用反向代理（如nginx）
                self.app.run(
                    host=self.host, 
                    port=self.port, 
                    debug=False, 
                    use_reloader=False,
                    threaded=True  # 启用多线程支持，提高并发性能
                )
            except OSError as e:
                if "Address already in use" in str(e):
                    print(f"✗ 端口 {self.port} 已被占用，请检查是否有其他服务正在运行")
                else:
                    print(f"✗ API服务器启动失败: {e}")
                import traceback
                traceback.print_exc()
            except Exception as e:
                print(f"✗ API服务器运行错误: {e}")
                import traceback
                traceback.print_exc()
        
        self.running = True
        self.server_thread = threading.Thread(target=run_server, daemon=True)
        self.server_thread.start()
        
        # 等待服务器启动
        import time
        time.sleep(0.5)
        print(f"✓ HTTP API服务器已启动")
        print(f"  API文档: http://{self.host}:{self.port}/")
        print(f"  battery_bms_status: http://{self.host}:{self.port}/api/battery_bms_status")
        print(f"  battery_bms_info: http://{self.host}:{self.port}/api/battery_bms_info")
        print(f"  chassis_control_command: POST http://{self.host}:{self.port}/api/chassis_control_command")
        print(f"  chassis_io_command: POST http://{self.host}:{self.port}/api/chassis_io_command")
    
    def stop(self):
        """停止API服务器"""
        self.running = False
        
        # 停止所有周期性发送
        self._stop_periodic_chassis_send()
        self._stop_periodic_io_send()
        
        # Flask服务器在daemon线程中会自动停止
        print("HTTP API服务器已停止")
    
    def is_running(self) -> bool:
        """检查服务器是否正在运行"""
        return self.running


"""
数据转换器
将解析后的CAN数据转换为前端使用的数据结构
"""
from typing import Dict, Any, Optional
from datetime import datetime


class DataConverter:
    """数据转换器，将解析结果转换为前端格式"""
    
    @staticmethod
    def _extract_alive_counter(parsed_data: Dict[str, Any]) -> Optional[int]:
        """
        提取心跳计数器（Alive Rolling Counter）
        
        Args:
            parsed_data: 解析后的数据
            
        Returns:
            心跳计数器值，如果未找到则返回None
        """
        for key in parsed_data.keys():
            if "Alive" in key and ("Rolling" in key or "Counter" in key):
                return parsed_data.get(key, None)
        # 如果没找到，尝试其他可能的字段名
        for key in parsed_data.keys():
            if "心跳" in key or "循环计数" in key:
                return parsed_data.get(key, None)
        return None
    
    @staticmethod
    def convert_to_frontend_format(parsed_data: Dict[str, Any], can_id: int) -> Optional[Dict[str, Any]]:
        """
        将解析后的数据转换为前端格式
        
        Args:
            parsed_data: can_parser解析后的数据
            can_id: CAN ID
            
        Returns:
            前端格式的数据字典，或None
        """
        can_id_hex = hex(can_id)
        
        # 根据CAN ID判断协议类型
        if can_id == 0x18C4E1EF:
            # 电池BMS信息反馈协议 (battery_bms_info)
            return DataConverter._convert_bms_info(parsed_data, can_id_hex)
        elif can_id == 0x18C4E2EF:
            # 电池BMS标志状态反馈协议 (battery_bms_status)
            return DataConverter._convert_bms_status(parsed_data, can_id_hex)
        elif can_id == 0x18C4D8EF:
            # 右后轮信息反馈协议 (right_rear_wheel_feedback)
            return DataConverter._convert_right_rear_wheel_feedback(parsed_data, can_id_hex)
        elif can_id == 0x18C4D7D0:
            # 底盘IO控制指令 (chassis_io_command)
            return DataConverter._convert_chassis_io_command(parsed_data, can_id_hex)
        elif can_id == 0x18C4D7EF:
            # 左后轮信息反馈协议 (left_rear_wheel_feedback)
            return DataConverter._convert_left_rear_wheel_feedback(parsed_data, can_id_hex)
        elif can_id == 0x18C4DAEF:
            # 底盘IO口状态反馈 (chassis_io_status_feedback)
            return DataConverter._convert_chassis_io_status_feedback(parsed_data, can_id_hex)
        elif can_id == 0x18C4D2EF:
            # 底盘控制反馈指令 (chassis_control_feedback)
            return DataConverter._convert_chassis_control_feedback(parsed_data, can_id_hex)
        elif can_id == 0x18C4D2D0:
            # 底盘控制指令 (chassis_control_command)
            return DataConverter._convert_chassis_control_command(parsed_data, can_id_hex)
        elif can_id == 0x18C4DEEF:
            # 底盘里程计反馈 (chassis_odometer_feedback)
            return DataConverter._convert_chassis_odometer_feedback(parsed_data, can_id_hex)
        elif can_id == 0x18C4EAEF:
            # 车辆故障状态反馈 (vehicle_fault_status_feedback)
            return DataConverter._convert_vehicle_fault_status_feedback(parsed_data, can_id_hex)
        
        return None
    
    @staticmethod
    def _convert_bms_status(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """
        转换电池BMS标志状态反馈数据 (battery_bms_status)
        包含18个字段：剩余电量百分比、12个保护标志、充电状态、最高/最低温度、心跳计数器等
        
        Args:
            parsed_data: 解析后的数据
            can_id: CAN ID字符串
            
        Returns:
            前端格式的数据
        """
        # 提取保护状态标志（12个保护标志）
        protection_flags = {
            "cell_over_voltage": parsed_data.get("单体过压保护", 0) == 1,
            "cell_under_voltage": parsed_data.get("单体欠压保护", 0) == 1,
            "group_over_voltage": parsed_data.get("整组过压保护", 0) == 1,
            "group_under_voltage": parsed_data.get("整组欠压保护", 0) == 1,
            "charge_over_temp": parsed_data.get("充电过温保护", 0) == 1,
            "charge_under_temp": parsed_data.get("充电低温保护", 0) == 1,
            "discharge_over_temp": parsed_data.get("放电过温保护", 0) == 1,
            "discharge_under_temp": parsed_data.get("放电低温保护", 0) == 1,
            "charge_over_current": parsed_data.get("充电过流保护", 0) == 1,
            "discharge_over_current": parsed_data.get("放电过流保护", 0) == 1,
            "short_circuit": parsed_data.get("短路保护", 0) == 1,
            "ic_fault": parsed_data.get("前端检测 IC 错误", 0) == 1,
            "mos_locked": parsed_data.get("软件锁定 MOS", 0) == 1
        }
        
        # 提取充电状态
        charge_state = parsed_data.get("充电状态", "未充电")
        
        # 提取心跳计数器（Alive Rolling Counter）
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "battery_bms_status",
            "data": {
                # 1. 当前剩余电量百分比
                "soc": parsed_data.get("当前剩余电量百分比", 0),
                
                # 2-13. 12个保护标志
                "protection_flags": protection_flags,
                
                # 14. 充电状态
                "charge_state": charge_state,
                
                # 15. 当前电池最高温度
                "battery_max_temperature": parsed_data.get("当前电池最高温度", 0.0),
                
                # 16. 当前电池最低温度
                "battery_min_temperature": parsed_data.get("当前电池最低温度", 0.0),
                
                # 17. 心跳信号（循环计数器）
                "alive_counter": alive_counter,
                
                # 18. BCC校验状态
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }
    
    @staticmethod
    def _convert_bms_info(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """
        转换电池BMS信息反馈数据 (battery_bms_info)
        包含4个字段：电压、电流、剩余容量、心跳计数器
        
        Args:
            parsed_data: 解析后的数据
            can_id: CAN ID字符串
            
        Returns:
            前端格式的数据
        """
        # 提取心跳计数器（Alive Rolling Counter）
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "battery_bms_info",
            "data": {
                # 1. 当前电池电压
                "voltage": parsed_data.get("当前电池电压", 0.0),
                
                # 2. 当前电池电流
                "current": parsed_data.get("当前电池电流", 0.0),
                
                # 3. 当前电池剩余容量
                "remaining_capacity": parsed_data.get("当前电池剩余容量", 0.0),
                
                # 4. 心跳信号（循环计数器）
                "alive_counter": alive_counter,
                
                # 5. BCC校验状态
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }

    @staticmethod
    def _convert_right_rear_wheel_feedback(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """转换右后轮信息反馈数据"""
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "right_rear_wheel_feedback",
            "data": {
                "speed": parsed_data.get("当前右后轮速度反馈", 0.0),
                "pulse_count": parsed_data.get("当前右后轮脉冲数反\n馈", 0),
                "alive_counter": alive_counter,
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }
    
    @staticmethod
    def _convert_left_rear_wheel_feedback(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """转换左后轮信息反馈数据"""
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "left_rear_wheel_feedback",
            "data": {
                "speed": parsed_data.get("当前左后轮速度反馈", 0.0),
                "pulse_count": parsed_data.get("当前左后轮脉冲数反\n馈", 0),
                "alive_counter": alive_counter,
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }
    
    @staticmethod
    def _convert_chassis_io_command(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """转换底盘IO控制指令数据"""
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        # 转向灯状态映射
        turn_signal_map = {0: "全关", 1: "开启左转向灯", 2: "开启右转向灯"}
        turn_signal = parsed_data.get("转向灯开关", 0)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "chassis_io_command",
            "data": {
                "io_enable": parsed_data.get("I/O 控制使能", 0) == 1,
                "turn_signal": turn_signal_map.get(turn_signal, f"未知({turn_signal})"),
                "turn_signal_raw": turn_signal,
                "contour_light": parsed_data.get("示廓灯灯开关", 0) == 1,
                "charge_force_power": parsed_data.get("充电强制上电标志位", 0) == 1,
                "alive_counter": alive_counter,
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }
    
    @staticmethod
    def _convert_chassis_io_status_feedback(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """转换底盘IO口状态反馈数据"""
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        # 转向灯状态映射
        turn_signal_map = {0: "全关", 1: "开启左转向灯", 2: "开启右转向灯"}
        turn_signal = parsed_data.get("转向灯开关状态反馈", 0)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "chassis_io_status_feedback",
            "data": {
                "io_enable_status": parsed_data.get("I/O 控制使能状态反\n馈", 0) == 1,
                "turn_signal": turn_signal_map.get(turn_signal, f"未知({turn_signal})"),
                "turn_signal_raw": turn_signal,
                "brake_light": parsed_data.get("制动灯开关状态反馈", 0) == 1,
                "contour_light": parsed_data.get("示廓灯开关状态反馈", 0) == 1,
                "front_bumper": parsed_data.get("前中防撞条开关状态\n反馈", 0) == 1,
                "rear_bumper": parsed_data.get("后中防撞条开关状态\n反馈", 0) == 1,
                "charge_force_power": parsed_data.get("充电强制上电标志位", 0) == 1,
                "alive_counter": alive_counter,
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }
    
    @staticmethod
    def _convert_chassis_control_feedback(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """转换底盘控制反馈指令数据"""
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        # 档位映射
        gear_map = {0: "disable", 1: "P档", 2: "R挡", 3: "N档", 4: "D档"}
        gear = parsed_data.get("目标档位", 0)
        
        # 运行模式映射
        mode_map = {0: "auto", 1: "remote", 2: "stop"}
        mode = parsed_data.get("当前车辆运行模式反\n馈", 0)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "chassis_control_feedback",
            "data": {
                "gear": gear_map.get(gear, f"未知({gear})"),
                "gear_raw": gear,
                "speed": parsed_data.get("当前车体速度反馈", 0.0),
                "steering_angle": parsed_data.get("当前车体转向角反馈 I", 0.0),
                "brake_status": parsed_data.get("当前车辆制动状态反\n馈", 0),
                "run_mode": mode_map.get(mode, f"未知({mode})"),
                "run_mode_raw": mode,
                "alive_counter": alive_counter,
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }
    
    @staticmethod
    def _convert_chassis_control_command(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """转换底盘控制指令数据"""
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        # 档位映射
        gear_map = {0: "disable", 1: "P档", 2: "R挡", 3: "N档", 4: "D档"}
        gear = parsed_data.get("目标挡位", 0)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "chassis_control_command",
            "data": {
                "target_gear": gear_map.get(gear, f"未知({gear})"),
                "target_gear_raw": gear,
                "target_speed": parsed_data.get("目标车体速度", 0.0),
                "target_steering_angle": parsed_data.get("目标车体转向角", 0.0),
                "target_brake": parsed_data.get("目标车辆制动", 0),
                "alive_counter": alive_counter,
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }
    
    @staticmethod
    def _convert_chassis_odometer_feedback(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """转换底盘里程计反馈数据"""
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "chassis_odometer_feedback",
            "data": {
                "total_distance": parsed_data.get("累计里程", 0.0)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", [])
            }
        }
    
    @staticmethod
    def _convert_vehicle_fault_status_feedback(parsed_data: Dict[str, Any], can_id: str) -> Dict[str, Any]:
        """转换车辆故障状态反馈数据"""
        alive_counter = DataConverter._extract_alive_counter(parsed_data)
        
        # 故障等级映射
        fault_level_map = {0: "无故障", 1: "1级故障", 2: "2级故障", 3: "3级故障"}
        fault_level = parsed_data.get("整车故障等级", 0)
        
        return {
            "timestamp": datetime.now().isoformat(),
            "source": "can_protocol",
            "message_type": "vehicle_fault_status_feedback",
            "data": {
                "fault_level": fault_level_map.get(fault_level, f"未知({fault_level})"),
                "fault_level_raw": fault_level,
                "auto_control_can_error": parsed_data.get("Auto 控制 CAN 通信\n错误", 0) == 1,
                "auto_io_can_error": parsed_data.get("Auto IO 控制 CAN 通\n信错误", 0) == 1,
                "eps_offline": parsed_data.get("EPS 掉线故障", 0) == 1,
                "eps_fault": parsed_data.get("EPS 故障", 0) == 1,
                "eps_mosfet_over_temp": parsed_data.get("EPS MOSFET 过温", 0) == 1,
                "eps_alarm": parsed_data.get("EPS 报警故障", 0) == 1,
                "eps_work_fault": parsed_data.get("EPS 工作故障", 0) == 1,
                "eps_over_current": parsed_data.get("EPS 超流故障", 0) == 1,
                "ehb_offline": parsed_data.get("EHB 掉线故障", 0) == 1,
                "ehb_mode_fault": parsed_data.get("EHB 运行模式故障", 0) == 1,
                "ehb_not_enabled": parsed_data.get("EHB 未使能故障", 0) == 1,
                "ehb_domain_drive_fault": parsed_data.get("EHB 域驱故障", 0) == 1,
                "ehb_angle_sensor_fault": parsed_data.get("EHB 角度传感器故障", 0) == 1,
                "ehb_center_fault": parsed_data.get("EHB 对中故障", 0) == 1,
                "ehb_motor_fault": parsed_data.get("EHB 电机故障", 0) == 1,
                "ehb_oil_pressure_sensor_fault": parsed_data.get("EHB 油压传感器故障", 0) == 1,
                "ehb_controller_over_voltage": parsed_data.get("EHB 控制器电压过高", 0) == 1,
                "ehb_controller_low_voltage": parsed_data.get("EHB 控制器电压低", 0) == 1,
                "ehb_can_error": parsed_data.get("EHB CAN 通信故障", 0) == 1,
                "ehb_controller_over_temp": parsed_data.get("EHB 控制器过温", 0) == 1,
                "ehb_oil_system_fault": parsed_data.get("EHB 油压系统故障", 0) == 1,
                "ehb_stroke_error": parsed_data.get("EHB 行程超差", 0) == 1,
                "ehb_oil_pressure_error": parsed_data.get("EHB 油压报错", 0) == 1,
                "motor_controller_fault": parsed_data.get("驱动电机控制器故障\n反馈", 0),
                "bms_can_offline": parsed_data.get("BMS CAN 通信掉线\n故障", 0) == 1,
                "emergency_stop": parsed_data.get("急停故障", 0) == 1,
                "remote_control_warning": parsed_data.get("遥控器关闭警告", 0) == 1,
                "remote_control_offline": parsed_data.get("遥控器接收机掉线故\n障", 0) == 1,
                "alive_counter": alive_counter,
                "bcc_valid": parsed_data.get("BCC_Valid", False)
            },
            "metadata": {
                "can_id": can_id,
                "raw_data": parsed_data.get("_raw_data", []),
                "bcc_warning": parsed_data.get("BCC_Warning", None)
            }
        }

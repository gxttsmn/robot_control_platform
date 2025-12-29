"""
CAN协议编码器
将前端JSON数据编码为CAN字节流
"""
import json
import struct
from typing import Dict, Any, Optional


class CanProtocolEncoder:
    """CAN协议编码器，将字段值编码为CAN字节流"""
    
    def __init__(self, protocol_file: str = "can_parser/protocols.json"):
        """
        初始化编码器，加载协议定义
        
        Args:
            protocol_file: 协议JSON文件路径
        """
        with open(protocol_file, 'r', encoding='utf-8') as f:
            self.protocols = json.load(f)
        
        # 构建协议名称到协议的映射
        self.name_to_protocol = {}
        for group_name, group in self.protocols.items():
            self.name_to_protocol[group_name] = group
    
    @staticmethod
    def _set_bits(value: int, start_bit: int, length: int, target: int) -> int:
        """
        在目标值中设置指定位段（LSB=bit0）
        
        Args:
            value: 要设置的值
            start_bit: 起始位
            length: 位长度
            target: 目标整数（uint64）
            
        Returns:
            设置后的目标值
        """
        if length == 0:
            return target
        
        # 创建掩码
        mask = ((1 << length) - 1) << start_bit
        
        # 清除目标位段
        target &= ~mask
        
        # 设置新值
        target |= (value & ((1 << length) - 1)) << start_bit
        
        return target
    
    def encode(self, protocol_name: str, field_values: Dict[str, Any], alive_counter: Optional[int] = None) -> Optional[bytes]:
        """
        编码协议数据
        
        Args:
            protocol_name: 协议名称（如 "chassis_control_command"）
            field_values: 字段值字典（如 {"目标挡位": "D档", "目标车体速度": 1.5}）
            alive_counter: Alive Counter值（如果为None，则从field_values中获取或使用0）
            
        Returns:
            编码后的8字节CAN数据，如果失败则返回None
        """
        if protocol_name not in self.name_to_protocol:
            print(f"✗ 未知协议: {protocol_name}")
            return None
        
        protocol = self.name_to_protocol[protocol_name]
        fields = protocol["fields"][1:]  # 跳过表头
        
        # 初始化8字节数据（全0）
        raw_u64 = 0
        
        # 处理所有字段（除了BCC）
        for field in fields:
            field_name = field["field_name"].strip()
            
            # 跳过BCC校验字段（最后处理）
            if "Check BCC" in field_name or "CheckBCC" in field_name:
                continue
            
            # 获取字段值
            if field_name not in field_values:
                # 如果是Alive Counter且未提供，使用默认值0
                if "Alive Rolling" in field_name or "心跳信号" in field_name:
                    if alive_counter is not None:
                        value = alive_counter
                    else:
                        value = 0
                else:
                    # 其他字段缺失，使用默认值0
                    value = 0
            else:
                value = field_values[field_name]
            
            # 解析字段定义
            start_bit = int(field["start_bit"])
            length = int(field["signal_length"])
            data_type = field["data_type"].strip().lower()
            resolution = float(field["resolution"])
            offset = float(field["offset"])
            
            # 处理特殊字段（枚举值）
            if field_name == "目标挡位":
                # 将档位字符串转换为数值
                gear_map = {
                    "disable": 0, "0": 0,
                    "P档": 1, "P": 1, "1": 1,
                    "R档": 2, "R": 2, "2": 2,
                    "N档": 3, "N": 3, "3": 3,
                    "D档": 4, "D": 4, "4": 4
                }
                if isinstance(value, str):
                    value = gear_map.get(value, 0)
                raw_value = int(value)
            elif field_name == "转向灯开关":
                # 将转向灯字符串转换为数值
                turn_map = {
                    "全关": 0, "关闭": 0, "0": 0,
                    "左转向": 1, "左": 1, "1": 1,
                    "右转向": 2, "右": 2, "2": 2
                }
                if isinstance(value, str):
                    value = turn_map.get(value, 0)
                raw_value = int(value)
            elif "Alive Rolling" in field_name or "心跳信号" in field_name:
                # Alive Counter直接使用整数值
                raw_value = int(value) & 0x0F  # 限制在0-15范围内
            else:
                # 普通字段：物理值 -> 原始值
                # 物理值 = 原始值 * resolution + offset
                # 原始值 = (物理值 - offset) / resolution
                if isinstance(value, (int, float)):
                    physical_value = float(value)
                    raw_value = int(round((physical_value - offset) / resolution))
                else:
                    raw_value = 0
            
            # 处理有符号数
            if data_type == "signed":
                # 确保值在有符号范围内
                max_val = (1 << (length - 1)) - 1
                min_val = -(1 << (length - 1))
                if raw_value > max_val:
                    raw_value = max_val
                elif raw_value < min_val:
                    raw_value = min_val
                # 转换为无符号表示（用于位操作）
                if raw_value < 0:
                    raw_value = (1 << length) + raw_value
            
            # 设置位段
            raw_u64 = self._set_bits(raw_value, start_bit, length, raw_u64)
        
        # 将uint64转换为8字节（小端序）
        data_bytes = struct.pack('<Q', raw_u64)
        
        # 计算BCC校验（Byte0 XOR Byte1 XOR ... XOR Byte6）
        bcc = 0
        for i in range(7):
            bcc ^= data_bytes[i]
        
        # 设置BCC到最后一个字节
        data_bytes = bytearray(data_bytes)
        data_bytes[7] = bcc
        
        return bytes(data_bytes)
    
    def get_can_id(self, protocol_name: str) -> Optional[int]:
        """
        获取协议的CAN ID
        
        Args:
            protocol_name: 协议名称
            
        Returns:
            CAN ID（整数），如果协议不存在则返回None
        """
        if protocol_name not in self.name_to_protocol:
            return None
        
        protocol = self.name_to_protocol[protocol_name]
        return int(protocol["can_id"], 16)


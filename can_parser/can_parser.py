# can_parser.py
import json
import struct
from typing import Dict, Any, Optional, Union

class CanProtocolParser:
    def __init__(self, protocol_file: str = "protocols.json"):
        """
        初始化解析器，加载协议定义
        :param protocol_file: 协议 JSON 文件路径
        """
        with open(protocol_file, 'r', encoding='utf-8') as f:
            self.protocols = json.load(f)
        
        # 构建 CAN ID 到协议的映射（整数 ID -> 协议对象）
        self.id_to_protocol = {}
        for group_name, group in self.protocols.items():
            can_id_int = int(group["can_id"], 16)
            self.id_to_protocol[can_id_int] = group

    @staticmethod
    def _extract_bits(value: int, start_bit: int, length: int) -> int:
        """从 uint64 中提取指定位段（LSB=bit0）"""
        if length == 0:
            return 0
        mask = (1 << length) - 1
        return (value >> start_bit) & mask

    @staticmethod
    def _sign_extend(value: int, bits: int) -> int:
        """对有符号整数进行符号扩展"""
        if bits <= 0:
            return value
        if value & (1 << (bits - 1)):
            value -= 1 << bits
        return value

    def parse(self, can_id: int, data: bytes) -> Optional[Dict[str, Any]]:
        """
        解析 CAN 报文
        :param can_id: CAN ID（整数，如 0x18C4E1EF）
        :param data: 原始数据（bytes，长度 <= 8）
        :return: 解析结果字典，或 None（ID 未注册）
        """
        if can_id not in self.id_to_protocol:
            return None
        
        protocol = self.id_to_protocol[can_id]
        return self._parse_by_protocol(data, protocol)

    def _parse_by_protocol(self, data: bytes, protocol: Dict[str, Any]) -> Dict[str, Any]:
        """根据协议定义解析数据"""
        if len(data) > 8:
            raise ValueError("CAN 数据长度不能超过 8 字节")
        
        # 补齐到 8 字节（高位补 0），按小端转为 uint64
        padded = data.ljust(8, b'\x00')
        raw_u64 = struct.unpack('<Q', padded)[0]  # '<' = little-endian

        result = {"_can_id": hex(int(protocol["can_id"], 16)), "_raw_data": list(data)}
        fields = protocol["fields"][1:]  # 跳过表头

        # 先解析所有普通字段
        for field in fields:
            name = field["field_name"].strip()
            if "Check BCC" in name or "CheckBCC" in name:
                continue  # 校验字段最后处理

            start_bit = int(field["start_bit"])
            length = int(field["signal_length"])
            data_type = field["data_type"].strip().lower()
            resolution = float(field["resolution"])
            offset = float(field["offset"])

            raw_val = self._extract_bits(raw_u64, start_bit, length)
            
            if data_type == "signed":
                raw_val = self._sign_extend(raw_val, length)
            
            physical_value = raw_val * resolution + offset

            # 特殊字段：充电状态（枚举映射）
            if name == "充电状态":
                charge_map = {
                    0: "未充电",
                    1: "手动充电",
                    2: "前充电桩充电",
                    3: "后充电桩充电"
                }
                result[name] = charge_map.get(int(physical_value), f"未知({physical_value})")
            else:
                # 对于百分比、开关量等，保留整数更清晰
                if resolution == 1 and offset == 0 and length <= 16:
                    result[name] = int(physical_value)
                else:
                    result[name] = round(physical_value, 6)

        # 处理 BCC 校验
        bcc_ok = True
        bcc_calc = 0
        for b in data[:7]:
            bcc_calc ^= b
        bcc_received = data[7] if len(data) > 7 else 0
        bcc_ok = (bcc_calc == bcc_received)

        result["BCC_Valid"] = bcc_ok
        if not bcc_ok:
            result["BCC_Warning"] = "校验失败！数据可能损坏"

        return result
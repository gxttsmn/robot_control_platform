"""
数据存储模块
存储最新的CAN协议解析数据，供HTTP API使用
"""
from typing import Dict, Any, Optional
from datetime import datetime
import threading


class DataStore:
    """数据存储类，线程安全地存储最新的协议数据"""
    
    def __init__(self):
        """初始化数据存储"""
        self._lock = threading.Lock()
        # 支持所有协议类型
        self._data = {}
        self._timestamps = {}
    
    def update_data(self, message_type: str, data: Dict[str, Any]):
        """
        更新协议数据（通用方法）
        
        Args:
            message_type: 消息类型（如 'battery_bms_status', 'right_rear_wheel_feedback' 等）
            data: 解析后的数据字典
        """
        with self._lock:
            self._data[message_type] = data
            self._timestamps[message_type] = datetime.now()
    
    def update_bms_status(self, data: Dict[str, Any]):
        """
        更新battery_bms_status数据（保留向后兼容）
        
        Args:
            data: 解析后的数据字典
        """
        self.update_data("battery_bms_status", data)
    
    def update_bms_info(self, data: Dict[str, Any]):
        """
        更新battery_bms_info数据（保留向后兼容）
        
        Args:
            data: 解析后的数据字典
        """
        self.update_data("battery_bms_info", data)
    
    def get_data(self, message_type: str) -> Optional[Dict[str, Any]]:
        """
        获取指定类型的协议数据（通用方法）
        
        Args:
            message_type: 消息类型
            
        Returns:
            完整的WebSocket格式数据（包含timestamp, source, message_type, data, metadata），如果无数据则返回None
        """
        with self._lock:
            if message_type not in self._data or self._data[message_type] is None:
                return None
            
            # 直接返回存储的完整数据（已经是WebSocket格式）
            return self._data[message_type]
    
    def get_bms_status(self) -> Optional[Dict[str, Any]]:
        """
        获取最新的battery_bms_status数据（保留向后兼容）
        
        Returns:
            完整的WebSocket格式数据（包含timestamp, source, message_type, data, metadata），如果无数据则返回None
        """
        return self.get_data("battery_bms_status")
    
    def get_bms_info(self) -> Optional[Dict[str, Any]]:
        """
        获取最新的battery_bms_info数据（保留向后兼容）
        
        Returns:
            完整的WebSocket格式数据（包含timestamp, source, message_type, data, metadata），如果无数据则返回None
        """
        return self.get_data("battery_bms_info")
    
    def get_all_data(self) -> Dict[str, Any]:
        """
        获取所有数据
        
        Returns:
            包含所有数据的字典
        """
        with self._lock:
            result = {}
            for message_type in self._data.keys():
                if self._data[message_type] is not None:
                    result[message_type] = {
                        "data": self._data[message_type],
                        "timestamp": self._timestamps[message_type].isoformat() if self._timestamps[message_type] else None
                    }
                else:
                    result[message_type] = None
            return result


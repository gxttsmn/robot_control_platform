"""
CAN数据发送器
向真实的CAN总线发送数据
"""
import threading
from typing import Optional


class CANSender:
    """CAN数据发送器"""
    
    def __init__(self, bus=None):
        """
        初始化CAN发送器
        
        Args:
            bus: CAN总线对象（can.Bus实例），如果为None则需要后续设置
        """
        self.bus = bus
        self._lock = threading.Lock()  # 线程锁，保护发送操作
        self._alive_counters = {}  # 存储每个协议的Alive Counter
    
    def set_bus(self, bus):
        """
        设置CAN总线对象
        
        Args:
            bus: CAN总线对象（can.Bus实例）
        """
        self.bus = bus
    
    def get_alive_counter(self, protocol_name: str) -> int:
        """
        获取并递增指定协议的Alive Counter
        
        Args:
            protocol_name: 协议名称
            
        Returns:
            当前的Alive Counter值（0-15循环）
        """
        with self._lock:
            if protocol_name not in self._alive_counters:
                self._alive_counters[protocol_name] = 0
            else:
                # 递增并循环（0-15）
                self._alive_counters[protocol_name] = (self._alive_counters[protocol_name] + 1) % 16
            return self._alive_counters[protocol_name]
    
    def reset_alive_counter(self, protocol_name: str):
        """
        重置指定协议的Alive Counter
        
        Args:
            protocol_name: 协议名称
        """
        with self._lock:
            self._alive_counters[protocol_name] = 0
    
    def send_message(self, can_id: int, data: bytes, timeout: float = 1.0) -> bool:
        """
        发送CAN消息
        
        Args:
            can_id: CAN ID（整数）
            data: CAN数据（bytes，长度应该为8）
            timeout: 发送超时时间（秒）
            
        Returns:
            发送成功返回True，失败返回False
        """
        if self.bus is None:
            print("✗ CAN总线未初始化，无法发送消息")
            return False
        
        if len(data) > 8:
            print(f"✗ CAN数据长度超过8字节: {len(data)}")
            return False
        
        try:
            import can
            
            # 确保数据长度为8字节
            if len(data) < 8:
                data = data.ljust(8, b'\x00')
            
            # 创建CAN消息
            message = can.Message(
                arbitration_id=can_id,
                data=data,
                is_extended_id=(can_id > 0x7FF)  # 标准帧ID范围0-0x7FF
            )
            
            # 发送消息
            with self._lock:
                self.bus.send(message, timeout=timeout)
            
            print(f"✓ 已发送CAN消息: ID=0x{can_id:08X}, Data={data.hex().upper()}")
            return True
            
        except ImportError:
            print("✗ 错误: 未安装 python-can 库")
            print("  请运行: pip install python-can")
            return False
        except Exception as e:
            # 检查是否是can.CanError
            try:
                import can
                if isinstance(e, can.CanError):
                    print(f"✗ CAN发送错误: {e}")
                else:
                    print(f"✗ 发送CAN消息时出错: {e}")
            except ImportError:
                print(f"✗ 发送CAN消息时出错: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def is_available(self) -> bool:
        """
        检查CAN发送器是否可用
        
        Returns:
            如果CAN总线已初始化则返回True
        """
        return self.bus is not None


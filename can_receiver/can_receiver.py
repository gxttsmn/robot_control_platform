"""
实际CAN数据接收器
从真实的CAN总线接收数据
"""
import threading
from typing import List, Optional, Callable


class CANReceiver:
    """实际CAN数据接收器"""
    
    def __init__(self, interface: str = "socketcan", channel: str = "can0", bitrate: int = 500000):
        """
        初始化CAN接收器
        
        Args:
            interface: CAN接口类型，如 "socketcan" (Linux), "pcan" (Windows), "vector" 等
            channel: CAN通道名称，如 "can0", "can1" 等
            bitrate: CAN总线波特率，默认500000 (500kbps)
        """
        self.interface = interface
        self.channel = channel
        self.bitrate = bitrate
        self.running = False
        self.callbacks: List[Callable] = []
        self.bus = None
        self.receive_thread: Optional[threading.Thread] = None
        
    def register_callback(self, callback: Callable):
        """
        注册数据接收回调函数
        
        Args:
            callback: 回调函数，接收 (can_id, data) 参数
        """
        self.callbacks.append(callback)
    
    def _notify_callbacks(self, can_id: int, data: bytes):
        """通知所有注册的回调函数"""
        for callback in self.callbacks:
            try:
                callback(can_id, data)
            except Exception as e:
                print(f"回调函数执行错误: {e}")
    
    def _receive_loop(self):
        """CAN数据接收循环（在单独线程中运行）"""
        try:
            import can
            print(f"正在初始化CAN总线: {self.interface}://{self.channel} @ {self.bitrate}bps")
            
            # 创建CAN总线对象
            self.bus = can.Bus(
                interface=self.interface,
                channel=self.channel,
                bitrate=self.bitrate
            )
            
            print(f"✓ CAN总线已连接: {self.interface}://{self.channel}")
            print("开始监听CAN数据...")
            
            # 接收循环
            while self.running:
                try:
                    # 接收CAN消息（超时1秒）
                    message = self.bus.recv(timeout=1.0)
                    
                    if message is not None:
                        # 提取CAN ID和数据
                        can_id = message.arbitration_id
                        data = bytes(message.data)
                        
                        # 打印接收到的原始数据（可选，用于调试）
                        # print(f"收到CAN数据: ID=0x{can_id:08X}, Data={data.hex()}")
                        
                        # 通知回调函数
                        self._notify_callbacks(can_id, data)
                        
                except can.CanError as e:
                    print(f"CAN接收错误: {e}")
                    # 继续接收，不中断
                    continue
                except Exception as e:
                    print(f"处理CAN消息时出错: {e}")
                    import traceback
                    traceback.print_exc()
                    continue
                    
        except ImportError:
            print("✗ 错误: 未安装 python-can 库")
            print("  请运行: pip install python-can")
            self.running = False
        except Exception as e:
            print(f"✗ CAN接收器初始化失败: {e}")
            import traceback
            traceback.print_exc()
            self.running = False
    
    def start(self):
        """启动CAN接收器"""
        if self.running:
            print("CAN接收器已在运行")
            return
        
        self.running = True
        # 在单独线程中运行接收循环
        self.receive_thread = threading.Thread(target=self._receive_loop, daemon=True)
        self.receive_thread.start()
        print("CAN接收器已启动")
    
    def stop(self):
        """停止CAN接收器"""
        self.running = False
        
        # 关闭CAN总线
        if self.bus is not None:
            try:
                self.bus.shutdown()
                print("CAN总线已关闭")
            except Exception as e:
                print(f"关闭CAN总线时出错: {e}")
        
        # 等待接收线程结束
        if self.receive_thread and self.receive_thread.is_alive():
            self.receive_thread.join(timeout=2.0)
        
        print("CAN接收器已停止")
    
    def is_running(self) -> bool:
        """检查接收器是否正在运行"""
        return self.running


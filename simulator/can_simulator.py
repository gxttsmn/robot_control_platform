"""
CAN数据模拟器
模拟CAN总线数据接收
"""
import random
import time
from typing import List, Optional, Callable


class CANSimulator:
    """CAN数据模拟器"""
    
    def __init__(self):
        """初始化模拟器"""
        self.running = False
        self.callbacks: List[Callable] = []
        
        # 模拟数据状态
        self.voltage = 48.0  # 电压 (V)
        self.current = 0.0   # 电流 (A)
        self.capacity = 40.0  # 容量 (Ah)
        self.soc = 85  # SOC (%)
        self.temperature = 25.0  # 温度 (°C)
        self.charge_state = 0  # 充电状态
        self.protection_flags = 0  # 保护标志位
        
        # CAN ID定义
        self.can_ids = {
            "battery_bms_status": 0x18C4E1EF,  # 电池BMS标志状态反馈
            "battery_bms_info": 0x18C4E2EF      # 电池BMS信息反馈
        }
    
    def register_callback(self, callback: Callable):
        """
        注册数据接收回调函数
        
        Args:
            callback: 回调函数，接收 (can_id, data) 参数
        """
        self.callbacks.append(callback)
    
    def _generate_bms_status_data(self) -> bytes:
        """
        生成电池BMS标志状态反馈数据 (0x18C4E1EF)
        
        数据格式:
        - Byte 0-1: 电压 (16位, 0.01V/bit)
        - Byte 2-3: 电流 (16位有符号, 0.01A/bit)
        - Byte 4-5: 容量 (16位, 0.01Ah/bit)
        - Byte 6: Alive Rolling Counter (4位) + 保留位
        - Byte 7: BCC校验
        """
        # 模拟电压变化 (45-50V)
        self.voltage = 45.0 + random.uniform(-1.0, 5.0)
        voltage_raw = int(self.voltage / 0.01)
        
        # 模拟电流变化 (-10A到+20A)
        self.current = random.uniform(-10.0, 20.0)
        current_raw = int(self.current / 0.01)
        if current_raw < 0:
            current_raw = current_raw & 0xFFFF  # 转换为16位有符号
        
        # 模拟容量变化
        self.capacity = max(0, min(40.0, self.capacity + random.uniform(-0.1, 0.1)))
        capacity_raw = int(self.capacity / 0.01)
        
        # Alive Rolling Counter (递增)
        if not hasattr(self, '_arc_counter'):
            self._arc_counter = 0
        self._arc_counter = (self._arc_counter + 1) % 16
        
        # 构建数据
        data = bytearray(8)
        # 电压 (小端序)
        data[0] = voltage_raw & 0xFF
        data[1] = (voltage_raw >> 8) & 0xFF
        # 电流 (小端序，有符号)
        data[2] = current_raw & 0xFF
        data[3] = (current_raw >> 8) & 0xFF
        # 容量 (小端序)
        data[4] = capacity_raw & 0xFF
        data[5] = (capacity_raw >> 8) & 0xFF
        # Alive Rolling Counter (bit 52-55)
        data[6] = self._arc_counter & 0x0F
        
        # 计算BCC校验 (Byte0 XOR Byte1 XOR ... XOR Byte6)
        bcc = 0
        for i in range(7):
            bcc ^= data[i]
        data[7] = bcc
        
        return bytes(data)
    
    def _generate_bms_info_data(self) -> bytes:
        """
        生成电池BMS信息反馈数据 (0x18C4E2EF)
        
        数据格式:
        - Byte 0: SOC百分比 (8位)
        - Byte 1: 保护标志位 (8位)
        - Byte 2: 保护标志位和充电状态 (8位)
        - Byte 3: 温度高字节
        - Byte 4: 温度低字节
        - Byte 5: 保留
        - Byte 6: Alive Rolling Counter
        - Byte 7: BCC校验
        """
        # 模拟SOC变化 (80-100%)
        self.soc = max(0, min(100, self.soc + random.randint(-2, 2)))
        
        # 模拟温度变化 (20-30°C)
        self.temperature = 20.0 + random.uniform(-2.0, 10.0)
        temp_raw = int((self.temperature + 40.0) / 0.1)  # 偏移40°C
        
        # 模拟保护标志位
        protection_byte1 = 0
        if random.random() > 0.7:  # 30%概率触发保护
            protection_byte1 |= (1 << 0)  # 单体过压保护
        if random.random() > 0.8:
            protection_byte1 |= (1 << 1)  # 单体欠压保护
        
        protection_byte2 = 0
        # 充电状态 (2位)
        self.charge_state = random.randint(0, 3)
        protection_byte2 |= (self.charge_state << 1)
        
        # Alive Rolling Counter
        if not hasattr(self, '_arc_counter_info'):
            self._arc_counter_info = 0
        self._arc_counter_info = (self._arc_counter_info + 1) % 16
        
        # 构建数据
        data = bytearray(8)
        data[0] = self.soc & 0xFF
        data[1] = protection_byte1 & 0xFF
        data[2] = protection_byte2 & 0xFF
        data[3] = (temp_raw >> 8) & 0xFF
        data[4] = temp_raw & 0xFF
        data[5] = 0  # 保留
        data[6] = self._arc_counter_info & 0x0F
        
        # 计算BCC校验
        bcc = 0
        for i in range(7):
            bcc ^= data[i]
        data[7] = bcc
        
        return bytes(data)
    
    def _notify_callbacks(self, can_id: int, data: bytes):
        """通知所有注册的回调函数"""
        for callback in self.callbacks:
            try:
                callback(can_id, data)
            except Exception as e:
                print(f"回调函数执行错误: {e}")
    
    def start(self, interval: float = 0.1):
        """
        开始模拟数据发送
        
        Args:
            interval: 发送间隔（秒），默认0.1秒（100ms）
        """
        self.running = True
        print(f"CAN模拟器启动，发送间隔: {interval*1000}ms")
        
        frame_count = 0
        while self.running:
            frame_count += 1
            
            # 每2帧发送一次状态数据，每帧都发送信息数据
            if frame_count % 2 == 0:
                # 发送电池BMS标志状态反馈
                status_data = self._generate_bms_status_data()
                self._notify_callbacks(self.can_ids["battery_bms_status"], status_data)
            
            # 发送电池BMS信息反馈
            info_data = self._generate_bms_info_data()
            self._notify_callbacks(self.can_ids["battery_bms_info"], info_data)
            
            time.sleep(interval)
    
    def stop(self):
        """停止模拟器"""
        self.running = False
        print("CAN模拟器已停止")
    
    def send_once(self):
        """发送一次数据（用于测试）"""
        status_data = self._generate_bms_status_data()
        self._notify_callbacks(self.can_ids["battery_bms_status"], status_data)
        
        info_data = self._generate_bms_info_data()
        self._notify_callbacks(self.can_ids["battery_bms_info"], info_data)

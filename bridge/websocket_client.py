"""
WebSocket客户端
连接到前端WebSocket服务器并发送数据
"""
import json
import time
import threading
from typing import Optional
import websocket
from websocket import WebSocketConnectionClosedException


class WebSocketClient:
    """WebSocket客户端，用于向前端发送数据"""
    
    def __init__(self, host: str = "localhost", port: int = 8360):
        """
        初始化WebSocket客户端
        
        Args:
            host: 前端服务器地址
            port: 前端服务器端口
        """
        self.host = host
        self.port = port
        self.url = f"ws://{host}:{port}"
        self.ws: Optional[websocket.WebSocketApp] = None
        self.connected = False
        self.reconnect_interval = 5  # 重连间隔（秒）
        self.reconnect_thread: Optional[threading.Thread] = None
        self.running = False
    
    def connect(self):
        """连接到WebSocket服务器"""
        try:
            print(f"正在连接到 WebSocket 服务器: {self.url}")
            
            self.ws = websocket.WebSocketApp(
                self.url,
                on_open=self._on_open,
                on_message=self._on_message,
                on_error=self._on_error,
                on_close=self._on_close
            )
            
            # 在单独线程中运行WebSocket
            self.running = True
            ws_thread = threading.Thread(target=self._run_websocket, daemon=True)
            ws_thread.start()
            
            # 等待连接建立
            timeout = 5
            start_time = time.time()
            while not self.connected and (time.time() - start_time) < timeout:
                time.sleep(0.1)
            
            if self.connected:
                print(f"✓ 已连接到 WebSocket 服务器: {self.url}")
            else:
                print(f"✗ 连接超时")
            
        except Exception as e:
            print(f"连接WebSocket服务器失败: {e}")
            self.connected = False
    
    def _run_websocket(self):
        """运行WebSocket客户端"""
        try:
            self.ws.run_forever()
        except Exception as e:
            print(f"WebSocket运行错误: {e}")
    
    def _on_open(self, ws):
        """连接打开回调"""
        self.connected = True
        print("WebSocket连接已建立")
    
    def _on_message(self, ws, message):
        """接收消息回调"""
        try:
            data = json.loads(message)
            print(f"收到前端消息: {data}")
        except Exception as e:
            print(f"解析前端消息失败: {e}")
    
    def _on_error(self, ws, error):
        """错误回调"""
        print(f"WebSocket错误: {error}")
        self.connected = False
    
    def _on_close(self, ws, close_status_code, close_msg):
        """连接关闭回调"""
        self.connected = False
        print(f"WebSocket连接已关闭: {close_status_code} - {close_msg}")
        
        # 自动重连
        if self.running:
            print(f"{self.reconnect_interval}秒后尝试重连...")
            time.sleep(self.reconnect_interval)
            self.connect()
    
    def send(self, data: dict):
        """
        发送数据到前端
        
        Args:
            data: 要发送的数据字典
        """
        if not self.connected or not self.ws:
            print("WebSocket未连接，无法发送数据")
            return False
        
        try:
            message = json.dumps(data, ensure_ascii=False)
            self.ws.send(message)
            return True
        except WebSocketConnectionClosedException:
            print("WebSocket连接已关闭")
            self.connected = False
            return False
        except Exception as e:
            print(f"发送数据失败: {e}")
            return False
    
    def disconnect(self):
        """断开连接"""
        self.running = False
        if self.ws:
            self.ws.close()
        self.connected = False
        print("WebSocket客户端已断开")
    
    def is_connected(self) -> bool:
        """检查是否已连接"""
        return self.connected

"""
WebSocket服务器
在8360端口监听，接收前端连接并发送数据
"""
import json
import asyncio
import websockets
from typing import Set, Optional
from datetime import datetime


class WebSocketServer:
    """WebSocket服务器，用于接收前端连接并发送数据"""
    
    def __init__(self, host: str = "localhost", port: int = 8360):
        """
        初始化WebSocket服务器
        
        Args:
            host: 服务器监听地址
            port: 服务器监听端口
        """
        self.host = host
        self.port = port
        self.clients: Set[websockets.WebSocketServerProtocol] = set()
        self.server: Optional[websockets.Serve] = None
        self.running = False
        self.loop: Optional[asyncio.AbstractEventLoop] = None  # 保存事件循环引用
    
    async def register_client(self, websocket: websockets.WebSocketServerProtocol):
        """注册新客户端"""
        try:
            self.clients.add(websocket)
            print(f"✓ 新客户端已连接 (总连接数: {len(self.clients)})")
            try:
                # 发送欢迎消息
                welcome_msg = {
                    "type": "system",
                    "message": "连接成功",
                    "timestamp": datetime.now().isoformat()
                }
                await websocket.send(json.dumps(welcome_msg, ensure_ascii=False))
                print(f"✓ 欢迎消息已发送")
            except Exception as e:
                print(f"⚠ 发送欢迎消息失败: {e}")
                import traceback
                traceback.print_exc()
                # 发送失败不影响连接，继续处理
        except Exception as e:
            print(f"✗ 注册客户端失败: {e}")
            import traceback
            traceback.print_exc()
            raise  # 重新抛出异常，让调用者处理
    
    async def unregister_client(self, websocket: websockets.WebSocketServerProtocol):
        """注销客户端"""
        self.clients.discard(websocket)
        print(f"✗ 客户端已断开 (剩余连接数: {len(self.clients)})")
    
    async def handle_client(self, websocket: websockets.WebSocketServerProtocol, *args):
        """
        处理客户端连接
        
        Args:
            websocket: WebSocket连接对象
            *args: 可变参数，可能包含path（不同版本的websockets库传递的参数不同）
        """
        # 获取path参数（如果存在）
        path = args[0] if args else ""
        
        try:
            # 注册客户端（如果失败，连接会被关闭）
            await self.register_client(websocket)
        except Exception as e:
            print(f"✗ 注册客户端时发生严重错误: {e}")
            import traceback
            traceback.print_exc()
            # 如果注册失败，尝试关闭连接
            try:
                await websocket.close(code=1011, reason="服务器内部错误: 注册客户端失败")
            except:
                pass
            return  # 直接返回，不再处理该连接
        
        try:
            # 保持连接，接收消息
            async for message in websocket:
                try:
                    data = json.loads(message)
                    print(f"收到客户端消息: {data}")
                    # 可以在这里处理客户端发送的指令
                except json.JSONDecodeError:
                    print(f"收到非JSON消息: {message}")
                except Exception as e:
                    print(f"⚠ 处理客户端消息失败: {e}")
                    import traceback
                    traceback.print_exc()
                    # 消息处理失败不影响连接，继续接收下一条消息
        except websockets.exceptions.ConnectionClosed as e:
            print(f"客户端连接已关闭: code={e.code}, reason={e.reason}")
        except websockets.exceptions.WebSocketException as e:
            print(f"WebSocket异常: {e}")
            import traceback
            traceback.print_exc()
        except Exception as e:
            print(f"✗ 处理客户端连接时发生未预期的错误: {e}")
            import traceback
            traceback.print_exc()
            # 发生未预期错误时，尝试正常关闭连接
            try:
                await websocket.close(code=1011, reason=f"服务器内部错误: {str(e)}")
            except:
                pass
        finally:
            # 确保注销客户端
            try:
                await self.unregister_client(websocket)
            except Exception as e:
                print(f"⚠ 注销客户端时出错: {e}")
    
    async def broadcast(self, data: dict):
        """
        向所有连接的客户端广播数据
        
        Args:
            data: 要发送的数据字典
        """
        if not self.clients:
            return
        
        message = json.dumps(data, ensure_ascii=False)
        disconnected_clients = set()
        
        for client in self.clients:
            try:
                await client.send(message)
            except websockets.exceptions.ConnectionClosed:
                disconnected_clients.add(client)
            except Exception as e:
                print(f"发送数据到客户端失败: {e}")
                disconnected_clients.add(client)
        
        # 清理断开的客户端
        for client in disconnected_clients:
            self.clients.discard(client)
    
    def send(self, data: dict):
        """
        同步方法：向所有连接的客户端发送数据
        这个方法使用保存的事件循环引用
        
        Args:
            data: 要发送的数据字典
        """
        if not self.running:
            return False
        
        if not self.loop:
            print("警告: 事件循环未初始化，无法发送数据")
            return False
        
        try:
            # 使用保存的事件循环引用发送数据
            if self.loop.is_running():
                asyncio.run_coroutine_threadsafe(self.broadcast(data), self.loop)
            else:
                # 如果循环未运行，尝试运行
                self.loop.run_until_complete(self.broadcast(data))
            
            return True
        except Exception as e:
            print(f"发送数据失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    async def start_server(self):
        """启动WebSocket服务器"""
        print(f"正在启动 WebSocket 服务器: ws://{self.host}:{self.port}")
        # 保存当前事件循环引用
        self.loop = asyncio.get_event_loop()
        # 直接使用handle_client，它现在使用*args来兼容不同版本的websockets库
        self.server = await websockets.serve(
            self.handle_client,
            self.host,
            self.port
        )
        self.running = True
        print(f"✓ WebSocket 服务器已启动，监听端口 {self.port}")
        print(f"  等待客户端连接...")
    
    async def stop_server(self):
        """停止WebSocket服务器"""
        self.running = False
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        
        # 关闭所有客户端连接
        if self.clients:
            await asyncio.gather(
                *[client.close() for client in self.clients],
                return_exceptions=True
            )
            self.clients.clear()
        
        print("WebSocket服务器已停止")
    
    def get_client_count(self) -> int:
        """获取当前连接的客户端数量"""
        return len(self.clients)
    
    def is_running(self) -> bool:
        """检查服务器是否正在运行"""
        return self.running


"""
主程序
CAN数据接收、解析并通过WebSocket和HTTP API发送到前端

使用方式：
1. 模拟器模式（默认，用于调试）:
   python main.py
   
2. 实际CAN总线模式（生产环境）:
   python main.py --real-can --can-channel can0
   
3. 自定义CAN参数:
   python main.py --real-can --can-interface socketcan --can-channel can0 --can-bitrate 500000

4. 禁用HTTP API:
   python main.py --disable-http-api

5. 自定义HTTP API端口:
   python main.py --http-api-port 9000

数据获取方式：
- WebSocket: ws://localhost:8360 (实时推送)
- HTTP API: 
  * GET http://localhost:8080/api/battery_bms_status - 获取battery_bms_status协议数据
  * GET http://localhost:8080/api/battery_bms_info - 获取battery_bms_info协议数据
  * GET http://localhost:8080/api/all - 获取所有协议数据
  * GET http://localhost:8080/api/health - 健康检查

注意：
- 默认使用模拟器模式，方便调试和开发
- 使用实际CAN需要安装python-can库: pip install python-can
- HTTP API需要安装Flask库: pip install flask
- Linux系统通常使用socketcan接口，Windows系统可能需要pcan或vector接口
- navigation_api_server 服务可按需以子进程方式启动（默认端口8081，详见 --enable-navigation-api）
"""
import sys
import time
import signal
import asyncio
import threading
import subprocess
from pathlib import Path
from typing import Optional

# 添加当前目录到路径
sys.path.insert(0, str(Path(__file__).parent))

from can_parser.can_parser import CanProtocolParser
from can_parser.can_encoder import CanProtocolEncoder
from simulator.can_simulator import CANSimulator
from bridge.data_converter import DataConverter
from bridge.websocket_server import WebSocketServer
# HTTP API服务（可选，需要安装Flask库）
try:
    from http_api.data_store import DataStore
    from http_api.api_server import APIServer
    HTTP_API_AVAILABLE = True
except ImportError:
    HTTP_API_AVAILABLE = False
    print("注意: http_api模块未找到，HTTP API功能将不可用")
# 实际CAN数据接收器（可选，需要安装python-can库）
try:
    from can_receiver.can_receiver import CANReceiver
    CAN_RECEIVER_AVAILABLE = True
except ImportError:
    CAN_RECEIVER_AVAILABLE = False
    print("注意: can_receiver模块未找到，将仅使用模拟器模式")

# CAN发送器（可选，需要安装python-can库）
try:
    from can_sender.can_sender import CANSender
    CAN_SENDER_AVAILABLE = True
except ImportError:
    CAN_SENDER_AVAILABLE = False
    print("注意: can_sender模块未找到，控制指令下发功能将不可用")

class NavigationAPISubprocess:
    """导航/HTTP API 子进程管理器（用于启动 navigation_api_server/ros2_http.py）"""

    def __init__(self, script_path: Path):
        self.script_path = script_path
        self.process: Optional[subprocess.Popen] = None

    def is_running(self) -> bool:
        """判断子进程是否仍在运行"""
        return self.process is not None and self.process.poll() is None

    def start(self) -> bool:
        """启动 navigation_api_server/ros2_http.py（以子进程运行）"""
        if not self.script_path.exists():
            print(f"⚠ navigation_api_server 服务脚本不存在: {self.script_path}")
            return False

        if self.is_running():
            print("⚠ navigation_api_server 服务已在运行，跳过启动")
            return True

        cmd = [sys.executable, str(self.script_path)]
        try:
            self.process = subprocess.Popen(cmd)
            print(f"✓ 已启动 navigation_api_server 子进程 (pid={self.process.pid}): {' '.join(cmd)}")
            # 说明：如果子进程因依赖缺失/端口占用等原因“秒退”，这里给出明确提示，便于在 systemd 日志中定位
            time.sleep(0.3)
            if self.process.poll() is not None:
                print(f"⚠ navigation_api_server 子进程已退出，exit_code={self.process.returncode}")
            return True
        except Exception as e:
            print(f"✗ 启动 navigation_api_server 子进程失败: {e}")
            self.process = None
            return False

    def stop(self, timeout_sec: float = 5.0):
        """停止 navigation_api_server 子进程"""
        if not self.is_running():
            return
        try:
            assert self.process is not None
            print("正在停止 navigation_api_server 子进程...")
            self.process.terminate()
            try:
                self.process.wait(timeout=timeout_sec)
            except subprocess.TimeoutExpired:
                print("⚠ navigation_api_server 子进程未在超时内退出，强制结束")
                self.process.kill()
                self.process.wait(timeout=timeout_sec)
            print("✓ navigation_api_server 子进程已停止")
        except Exception as e:
            print(f"⚠ 停止 navigation_api_server 子进程异常: {e}")
        finally:
            self.process = None


class CANDataBridge:
    """CAN数据桥接器，连接CAN模拟器/实际CAN接收器、解析器和WebSocket服务器"""
    
    def __init__(self, host: str = "localhost", port: int = 8360, use_real_can: bool = False, 
                 can_interface: str = "socketcan", can_channel: str = "can0", can_bitrate: int = 500000,
                 enable_http_api: bool = True, http_api_host: str = "0.0.0.0", http_api_port: int = 8080,
                 filter_unknown_can_ids: bool = True,
                 enable_navigation_api: bool = False):
        """
        初始化桥接器
        
        Args:
            host: WebSocket服务器监听地址
            port: WebSocket服务器监听端口
            use_real_can: 是否使用实际CAN总线（False=使用模拟器，True=使用实际CAN）
            can_interface: CAN接口类型（仅当use_real_can=True时有效）
            can_channel: CAN通道名称（仅当use_real_can=True时有效）
            can_bitrate: CAN总线波特率（仅当use_real_can=True时有效）
            enable_http_api: 是否启用HTTP API服务（默认：True）
            http_api_host: HTTP API服务器监听地址（默认：0.0.0.0）
            http_api_port: HTTP API服务器监听端口（默认：8080）
            filter_unknown_can_ids: 是否过滤未定义的CAN ID（默认：True，不打印未知CAN ID的日志）
            enable_navigation_api: 是否以子进程方式启用 navigation_api_server/ros2_http.py（默认：False）
        """
        print("=" * 60)
        print("CAN数据桥接系统")
        print("=" * 60)
        
        # 初始化组件
        print("\n[1/6] 初始化CAN协议解析器...")
        protocol_file = Path(__file__).parent / "can_parser" / "protocols.json"
        self.parser = CanProtocolParser(str(protocol_file))
        print("✓ CAN协议解析器已加载")
        
        # 初始化CAN协议编码器（用于控制指令下发）
        print("\n[2/6] 初始化CAN协议编码器...")
        self.encoder = CanProtocolEncoder(str(protocol_file))
        print("✓ CAN协议编码器已加载")
        
        # 初始化数据存储（用于HTTP API）
        self.data_store = None
        if enable_http_api and HTTP_API_AVAILABLE:
            print("\n[3/6] 初始化数据存储...")
            self.data_store = DataStore()
            print("✓ 数据存储已初始化")
        elif enable_http_api and not HTTP_API_AVAILABLE:
            print("\n[3/6] 警告: HTTP API功能不可用（Flask未安装）")
            print("  提示: 安装Flask库以启用HTTP API: pip install flask")
        
        # 根据配置选择使用实际CAN还是模拟器
        self.use_real_can = use_real_can
        self.simulator = None
        self.can_receiver = None
        self.can_sender = None
        
        if use_real_can:
            if not CAN_RECEIVER_AVAILABLE:
                print("\n[4/6] 警告: 实际CAN接收器不可用，切换到模拟器模式")
                print("  提示: 安装python-can库以使用实际CAN: pip install python-can")
                use_real_can = False
        
        if use_real_can:
            print("\n[4/6] 初始化实际CAN数据接收器...")
            self.can_receiver = CANReceiver(
                interface=can_interface,
                channel=can_channel,
                bitrate=can_bitrate
            )
            print("✓ 实际CAN接收器已初始化")
            
            # 初始化CAN发送器（与接收器共享同一个bus）
            print("\n[5/6] 初始化CAN数据发送器...")
            if CAN_SENDER_AVAILABLE:
                self.can_sender = CANSender()
                # 注意：bus对象在接收器启动后才会创建，这里先创建发送器
                # 在接收器启动后，需要将bus对象传递给发送器
                print("✓ CAN数据发送器已初始化（等待接收器启动后连接）")
            else:
                print("⚠ CAN数据发送器不可用（控制指令下发功能将不可用）")
        else:
            print("\n[4/6] 初始化CAN数据模拟器（调试模式）...")
            self.simulator = CANSimulator()
            print("✓ CAN数据模拟器已初始化")
        
            # 模拟器模式下，发送器不可用
            print("\n[5/6] 注意: 模拟器模式下，CAN发送器不可用")
            print("  提示: 使用 --real-can 参数以启用控制指令下发功能")
        
        print("\n[6/6] 初始化WebSocket服务器...")
        self.ws_server = WebSocketServer(host=host, port=port)
        print("✓ WebSocket服务器已初始化")
        
        # 初始化HTTP API服务器
        self.api_server = None
        if enable_http_api and HTTP_API_AVAILABLE and self.data_store:
            print("\n[7/6] 初始化HTTP API服务器...")
            self.api_server = APIServer(
                host=http_api_host,
                port=http_api_port,
                data_store=self.data_store,
                encoder=self.encoder,
                sender=self.can_sender
            )
            print("✓ HTTP API服务器已初始化")
        else:
            print("\n[7/6] HTTP API服务器未启用")
        
        print("\n[注册回调] 注册数据回调...")
        if use_real_can and self.can_receiver:
            self.can_receiver.register_callback(self._on_can_data_received)
            print("✓ 实际CAN数据回调已注册")
        else:
            self.simulator.register_callback(self._on_can_data_received)
            print("✓ 模拟器数据回调已注册")
        
        print("✓ 所有组件初始化完成")
        
        self.running = False
        self.loop = None
        self.server_task = None
        self.filter_unknown_can_ids = filter_unknown_can_ids
        # 记录已遇到的未知CAN ID，避免重复打印
        self._unknown_can_ids = set()

        # navigation_api_server 服务（可选，子进程方式）
        self.enable_navigation_api = enable_navigation_api
        nav_script_path = Path(__file__).parent / "navigation_api_server" / "ros2_http.py"
        self.navigation_api = NavigationAPISubprocess(nav_script_path) if enable_navigation_api else None
    
    def _on_can_data_received(self, can_id: int, data: bytes):
        """
        CAN数据接收回调
        
        Args:
            can_id: CAN ID
            data: CAN数据
        """
        try:
            # 解析CAN数据
            parsed_data = self.parser.parse(can_id, data)
            
            if parsed_data:
                # 转换为前端格式
                frontend_data = DataConverter.convert_to_frontend_format(parsed_data, can_id)
                
                if frontend_data:
                    # 更新数据存储（用于HTTP API）
                    if self.data_store:
                        message_type = frontend_data.get('message_type')
                        if message_type:
                            # 使用通用方法更新所有协议数据
                            self.data_store.update_data(message_type, frontend_data)
                    
                    # 通过WebSocket服务器发送到前端
                    success = self.ws_server.send(frontend_data)
                    
                    # 说明：以下为高频调试日志（每帧都会打印），会导致控制台刷新过快。
                    # 如需排查 WebSocket 发送状态，可临时取消注释。
                    # if success:
                    #     client_count = self.ws_server.get_client_count()
                    #     print(f"✓ 已发送数据: {frontend_data['message_type']} (CAN ID: {hex(can_id)}, 客户端数: {client_count})")
                    # else:
                    #     print(f"✗ 发送失败: {frontend_data['message_type']} (CAN ID: {hex(can_id)})")
                else:
                    print(f"✗ 数据转换失败: CAN ID {hex(can_id)}")
            else:
                # 未知CAN ID处理
                if not self.filter_unknown_can_ids:
                    # 如果不过滤，每次都打印
                    print(f"✗ 解析失败: 未知CAN ID {hex(can_id)}")
                elif can_id not in self._unknown_can_ids:
                    # 如果过滤，只打印第一次遇到的未知CAN ID
                    self._unknown_can_ids.add(can_id)
                    print(f"⚠ 未知CAN ID {hex(can_id)} (已过滤，后续不再提示)")
                    print(f"  提示: 如需解析此CAN ID，请在protocols.json中添加协议定义")
        
        except Exception as e:
            print(f"✗ 处理CAN数据时出错: {e}")
            import traceback
            traceback.print_exc()
    
    def start(self):
        """启动系统"""
        print("\n" + "=" * 60)
        print("启动系统...")
        print("=" * 60)
        
        # 启动 navigation_api_server 服务（可选，子进程）
        if self.navigation_api:
            print("\n启动 navigation_api_server 服务...")
            self.navigation_api.start()
        
        # 创建新的事件循环（在单独线程中运行）
        def run_event_loop():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.server_task = self.loop.create_task(self.ws_server.start_server())
            try:
                self.loop.run_forever()
            except Exception as e:
                print(f"WebSocket服务器事件循环错误: {e}")
                import traceback
                traceback.print_exc()
        
        # 在单独线程中运行WebSocket服务器
        server_thread = threading.Thread(target=run_event_loop, daemon=True)
        server_thread.start()
        
        # 等待服务器启动
        time.sleep(1)
        
        if not self.ws_server.is_running():
            print("\n警告: WebSocket服务器启动失败")
            return
        
        # 启动HTTP API服务器
        if self.api_server:
            self.api_server.start()
        
        # 启动CAN数据源（实际CAN或模拟器）
        self.running = True
        
        if self.use_real_can and self.can_receiver:
            print("\n开始监听实际CAN总线数据...")
            print("按 Ctrl+C 停止\n")
            # 启动实际CAN接收器
            self.can_receiver.start()
            
            # 等待接收器初始化bus对象，然后将bus传递给发送器
            if self.can_sender:
                print("等待CAN总线连接...")
                max_wait = 5  # 最多等待5秒
                wait_count = 0
                while wait_count < max_wait:
                    if self.can_receiver.bus is not None:
                        self.can_sender.set_bus(self.can_receiver.bus)
                        print("✓ CAN发送器已连接到总线")
                        break
                    time.sleep(0.5)
                    wait_count += 0.5
                
                if self.can_sender.bus is None:
                    print("⚠ 警告: CAN发送器未能连接到总线（控制指令下发功能可能不可用）")
        else:
            print("\n开始模拟CAN数据接收（调试模式）...")
            print("按 Ctrl+C 停止\n")
            # 在单独线程中运行模拟器
            sim_thread = threading.Thread(target=self.simulator.start, args=(0.1,), daemon=True)
            sim_thread.start()
        
        try:
            # 主线程等待
            while self.running:
                time.sleep(1)
        
        except KeyboardInterrupt:
            print("\n\n收到停止信号...")
            self.stop()
    
    def stop(self):
        """停止系统"""
        print("正在停止系统...")
        self.running = False

        # 停止 navigation_api_server 服务（可选）
        if self.navigation_api:
            self.navigation_api.stop()
        
        # 停止HTTP API服务器
        if self.api_server:
            self.api_server.stop()
        
        # 停止CAN数据源（实际CAN或模拟器）
        if self.use_real_can and self.can_receiver:
            self.can_receiver.stop()
        elif self.simulator:
            self.simulator.stop()
        
        # 停止WebSocket服务器
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.ws_server.stop_server(), self.loop)
            time.sleep(0.5)
            self.loop.call_soon_threadsafe(self.loop.stop)
        
        print("系统已停止")


def main():
    """主函数"""
    import argparse
    
    parser = argparse.ArgumentParser(description="CAN数据桥接系统")
    parser.add_argument("--host", type=str, default="localhost", help="WebSocket服务器监听地址 (默认: localhost)")
    parser.add_argument("--port", type=int, default=8360, help="WebSocket服务器监听端口 (默认: 8360)")
    
    # 实际CAN总线参数
    parser.add_argument("--real-can", action="store_true", help="使用实际CAN总线（默认: 使用模拟器）")
    parser.add_argument("--can-interface", type=str, default="socketcan", 
                        help="CAN接口类型 (默认: socketcan, Linux常用: socketcan, Windows常用: pcan/vector)")
    parser.add_argument("--can-channel", type=str, default="can0", 
                        help="CAN通道名称 (默认: can0)")
    parser.add_argument("--can-bitrate", type=int, default=500000, 
                        help="CAN总线波特率 (默认: 500000, 即500kbps)")
    
    # HTTP API参数
    parser.add_argument("--disable-http-api", action="store_true", 
                        help="禁用HTTP API服务 (默认: 启用)")
    parser.add_argument("--http-api-host", type=str, default="0.0.0.0", 
                        help="HTTP API服务器监听地址 (默认: 0.0.0.0)")
    parser.add_argument("--http-api-port", type=int, default=8080, 
                        help="HTTP API服务器监听端口 (默认: 8080)")
    
    # CAN ID过滤参数
    parser.add_argument("--show-unknown-can-ids", action="store_true", 
                        help="显示所有未知CAN ID的日志（默认: 只显示第一次遇到的未知CAN ID）")

    # navigation_api_server 参数（可选）
    parser.add_argument("--enable-navigation-api", action="store_true",
                        help="启用 navigation_api_server/ros2_http.py 服务（子进程方式启动，默认: 关闭）")
    
    args = parser.parse_args()
    
    # 创建桥接器
    bridge = CANDataBridge(
        host=args.host, 
        port=args.port,
        use_real_can=args.real_can,
        can_interface=args.can_interface,
        can_channel=args.can_channel,
        can_bitrate=args.can_bitrate,
        enable_http_api=not args.disable_http_api,
        http_api_host=args.http_api_host,
        http_api_port=args.http_api_port,
        filter_unknown_can_ids=not args.show_unknown_can_ids,
        enable_navigation_api=args.enable_navigation_api,
    )
    
    # 注册信号处理
    def signal_handler(sig, frame):
        bridge.stop()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # 启动系统
    bridge.start()


if __name__ == "__main__":
    main()

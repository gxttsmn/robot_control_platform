# robot_api.py

from fastapi import FastAPI, HTTPException

from pydantic import BaseModel

import threading

import time

import logging

from transitions import Machine

from systemd._daemon import notify

import sys

import subprocess

import os

import signal

from pathlib import Path

from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
from fastapi import FastAPI, Request  # ✅ 导入FastAPI和Request
from fastapi.middleware.cors import CORSMiddleware  # ✅ 导入CORS

app = FastAPI(title="Robot Control API", version="1.0.0")

# ✅ 2. 然后添加CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://evaluation.rceid.com:8184"],  # 生产环境建议明确指定: ["http://evaluation.rceid.com:8184"]
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# ----------------------------

# 1. Script Status - 脚本状态定义

# ----------------------------

class ScriptStatus(Enum):
    """脚本状态枚举"""
    NOT_STARTED = "not_started"  # 未启动
    STARTING = "starting"  # 启动中
    RUNNING = "running"  # 运行中（进程在运行）
    VERIFIED = "verified"  # 已验证（ROS2节点已确认运行）
    EXECUTING = "executing"  # 执行中（节点已报告正在执行任务）
    SUCCESS = "success"  # 执行成功（节点主动报告成功）
    FAILED = "failed"  # 启动失败或执行失败
    STOPPED = "stopped"  # 已停止


@dataclass
class ScriptInfo:
    """脚本信息"""
    name: str
    status: ScriptStatus
    process: Optional[subprocess.Popen] = None
    pid: Optional[int] = None
    start_time: Optional[float] = None
    error_message: Optional[str] = None
    ros2_nodes: Optional[List[str]] = None  # 检测到的ROS2节点列表
    verification_time: Optional[float] = None  # 验证时间
    # 节点主动反馈的信息
    node_feedback: Optional[Dict] = None  # 节点报告的执行结果
    last_feedback_time: Optional[float] = None  # 最后反馈时间
    # 进程管理相关
    last_check_time: Optional[float] = None  # 最后检查时间
    exit_code: Optional[int] = None  # 进程退出码
    is_communicated: bool = False  # 是否已调用 communicate() 清理资源
    
    def __post_init__(self):
        """初始化后处理"""
        if self.node_feedback is None:
            self.node_feedback = None  # 保持为None，使用时再创建
        if self.last_check_time is None and self.start_time:
            # 如果有启动时间，使用启动时间作为初始检查时间
            self.last_check_time = self.start_time
        elif self.last_check_time is None:
            # 否则使用当前时间
            self.last_check_time = time.time()


# ----------------------------

# 2. ROS2 Node Detector - ROS2节点检测器

# ----------------------------

class ROS2NodeDetector:
    """检测ROS2节点和话题是否可用"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        # 脚本与预期ROS2节点的映射关系
        self.script_node_mapping = {
            'rslidar_start.sh': ['rslidar'],
            'rs_convert.sh': ['rs_converter'],
            'fastlio_start.sh': ['fast_lio'],
            'imu_start.sh': ['yesense_pub'],  
            'akm_car_start.sh': ['nav2', 'bt_navigator', 'planner_server'],
            'frmax_start.sh': ['can_control', 'yhs_can'],
            'rtabmap_start.sh': ['rtabmap'],
            'uwbfollow_start.sh': ['uwb'],
            'livox_start.sh': ['livox'],
            'liosam_start.sh': ['lio_sam'],
            'camera_start.sh': ['camera'],
            'cmd_shanmao_start.sh': ['cmd_vel_shaper'],
        }
    
    def check_ros2_node_exists(self, node_name_pattern: str, timeout: float = 10.0) -> bool:
        """检查ROS2节点是否存在"""
        try:
            # 日志：节点检测开始
            self.logger.debug(f"[节点检测] 开始检测节点: {node_name_pattern}, 超时: {timeout}秒")
            
            # 在systemd服务中，需要确保ROS2环境正确加载
            # 方法1: 使用bash -c来source ROS2环境并执行命令
            ros2_setup = "/opt/ros/humble/setup.bash"
            ros2_bin = "/opt/ros/humble/bin/ros2"
            
            # 构建命令：source ROS2环境并执行ros2 node list
            # 使用绝对路径确保能找到ros2命令
            if os.path.exists(ros2_setup):
                if os.path.exists(ros2_bin):
                    # 使用绝对路径调用ros2命令
                    cmd = f". {ros2_setup} && {ros2_bin} node list"
                else:
                    # 如果绝对路径不存在，尝试PATH中的ros2
                    cmd = f". {ros2_setup} && ros2 node list"
                
                result = subprocess.run(
                    ['bash', '-c', cmd],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    # 确保使用当前环境变量（包括ROS_DOMAIN_ID等）
                    env=os.environ.copy()
                )
            elif os.path.exists(ros2_bin):
                # 方法2: 如果setup.bash不存在，直接使用绝对路径
                result = subprocess.run(
                    [ros2_bin, 'node', 'list'],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    env=os.environ.copy()
                )
            else:
                # 方法3: 尝试PATH中的ros2
                result = subprocess.run(
                    ['ros2', 'node', 'list'],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    env=os.environ.copy()
                )
            
            # 检查命令执行结果
            if result.returncode == 0:
                nodes = result.stdout.strip().split('\n')
                # 过滤空行和警告信息
                nodes = [n.strip() for n in nodes if n.strip() and not n.strip().startswith('WARNING')]
                # 检查是否有匹配的节点
                for node in nodes:
                    if node_name_pattern.lower() in node.lower():
                        # 日志：节点检测成功
                        self.logger.debug(f"[节点检测] 找到节点: {node} (匹配模式: {node_name_pattern})")
                        return True
                # 日志：节点检测未找到
                self.logger.debug(f"[节点检测] 未找到匹配节点: {node_name_pattern}, 已检查节点: {len(nodes)}")
                return False
            else:
                # 命令执行失败，记录错误信息
                error_msg = result.stderr.strip() if result.stderr else "Unknown error"
                if "command not found" in error_msg.lower() or "No such file" in error_msg.lower():
                    self.logger.error(f"ros2 command not found. Error: {error_msg}")
                else:
                    self.logger.warning(f"ros2 node list failed (returncode={result.returncode}): {error_msg}")
                return False
            
        except subprocess.TimeoutExpired:
            self.logger.warning(f"Timeout checking ROS2 node: {node_name_pattern}")
            return False
        except FileNotFoundError:
            self.logger.error("ros2 command not found. Is ROS2 installed?")
            return False
        except Exception as e:
            self.logger.error(f"Error checking ROS2 node {node_name_pattern}: {e}")
            return False
    
    def verify_script_nodes(self, script_name: str, wait_time: float = 5.0) -> Tuple[bool, List[str]]:
        """验证脚本启动的ROS2节点是否可用"""
        expected_nodes = self.script_node_mapping.get(script_name, [])
        
        if not expected_nodes:
            # 如果没有定义预期节点，只检查进程是否运行
            self.logger.debug(f"[节点验证] 脚本: {script_name}, 无预期节点定义，跳过验证")
            return True, []
        
        # 日志：节点验证开始
        self.logger.debug(f"[节点验证] 脚本: {script_name}, 等待时间: {wait_time}秒, 预期节点: {expected_nodes}")
        
        # 等待节点启动
        time.sleep(wait_time)
        
        found_nodes = []
        for node_pattern in expected_nodes:
            if self.check_ros2_node_exists(node_pattern):
                found_nodes.append(node_pattern)
        
        # 如果至少找到一个节点，认为验证成功
        success = len(found_nodes) > 0
        # 日志：节点验证结果
        self.logger.debug(f"[节点验证] 脚本: {script_name}, 验证结果: {'成功' if success else '失败'}, 找到节点: {found_nodes}, 预期节点: {expected_nodes}")
        return success, found_nodes


# ----------------------------

# 3. Script Manager - 脚本管理器（增强版）

# ----------------------------

class ScriptManager:
    """管理ROS2启动脚本的生命周期，带状态反馈"""
    
    def __init__(self, script_dir: str = ".", monitor_interval: float = 5.0):
        self.script_dir = Path(script_dir)
        self.scripts: Dict[str, ScriptInfo] = {}  # 使用ScriptInfo替代简单的process字典
        self.node_detector = ROS2NodeDetector()
        self.logger = logging.getLogger(__name__)
        
        # 兼容旧接口
        self.processes: Dict[str, subprocess.Popen] = {}
        
        # 进程监控配置
        self.monitor_interval = monitor_interval  # 监控检查间隔（秒）
        self.process_timeout = 300.0  # 进程超时时间（秒），超过此时间无响应视为异常
        self._monitor_running = False
        self._monitor_thread = None
        
        # 启动进程监控线程
        self._start_process_monitor()
        
    def start_script(self, script_name: str, delay: float = 0, verify_nodes: bool = True) -> Tuple[bool, Optional[str]]:
        """启动一个脚本，返回(成功标志, 错误信息)
        
        Args:
            script_name: 脚本名称
            delay: 启动后等待时间（秒）
            verify_nodes: 是否验证ROS2节点
            
        Returns:
            (success: bool, error_message: Optional[str])
        """
        # 日志：脚本启动开始
        self.logger.info(f"[启动脚本] 脚本: {script_name}, 延迟: {delay}秒, 验证节点: {verify_nodes}")
        
        script_path = self.script_dir / script_name
        
        if not script_path.exists():
            error_msg = f"Script not found: {script_path}"
            self.logger.error(error_msg)
            # 更新脚本状态
            if script_name in self.scripts:
                self.scripts[script_name].status = ScriptStatus.FAILED
                self.scripts[script_name].error_message = error_msg
            return False, error_msg
            
        # 检查脚本是否已经在运行（通过进程检查，而不是状态检查）
        if script_name in self.scripts:
            script_info = self.scripts[script_name]
            # 检查进程是否实际在运行
            if script_info.process and script_info.process.poll() is None:
                # 进程正在运行，不需要重新启动
                self.logger.info(f"Script {script_name} is already running (PID: {script_info.pid}), skipping restart")
                return True, None
            else:
                # 进程已停止，清理旧信息
                self.logger.info(f"Script {script_name} process has stopped, will restart")
                if script_info.process:
                    try:
                        script_info.process.terminate()
                        script_info.process.wait(timeout=2)
                    except:
                        pass
        
        # 初始化脚本信息
        script_info = ScriptInfo(
            name=script_name,
            status=ScriptStatus.STARTING,
            start_time=time.time()
        )
        self.scripts[script_name] = script_info
        
        try:
            # 准备环境变量，确保 GUI 应用（如 Rviz）能够正常启动
            # 从当前环境继承，并确保 DISPLAY 等 GUI 相关变量存在
            env = os.environ.copy()
            
            # 如果 DISPLAY 未设置，使用默认值
            # 注意：最好在 systemd 服务文件中设置 DISPLAY 环境变量
            if 'DISPLAY' not in env or not env['DISPLAY']:
                # :0 通常是本地桌面环境的第一屏
                env['DISPLAY'] = ':0'
                self.logger.info(f"[环境变量] DISPLAY 未设置，使用默认值: {env['DISPLAY']}")
            else:
                self.logger.debug(f"[环境变量] DISPLAY: {env['DISPLAY']}")
            
            # 确保 XAUTHORITY 也设置（如果需要）
            if 'XAUTHORITY' not in env:
                xauth_paths = [
                    os.path.expanduser('~/.Xauthority'),
                    '/run/user/{}/gdm/Xauthority'.format(os.getuid()),
                ]
                for xauth_path in xauth_paths:
                    if os.path.exists(xauth_path):
                        env['XAUTHORITY'] = xauth_path
                        self.logger.debug(f"[环境变量] XAUTHORITY: {xauth_path}")
                        break
            
            # 启动脚本（后台运行）
            # 使用 preexec_fn=os.setsid 创建新的进程组，便于后续终止整个进程树
            process = subprocess.Popen(
                ["bash", str(script_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(self.script_dir),
                env=env,  # 传递环境变量
                preexec_fn=os.setsid  # 创建新的进程组，确保可以终止所有子进程
            )
            
            script_info.process = process
            script_info.pid = process.pid
            script_info.status = ScriptStatus.RUNNING
            script_info.start_time = time.time()
            script_info.last_check_time = time.time()
            script_info.is_communicated = False  # 标记为未清理
            script_info.exit_code = None
            
            # 兼容旧接口
            self.processes[script_name] = process
            
            # 日志：进程启动成功
            self.logger.info(f"[启动脚本] 脚本: {script_name}, PID: {process.pid}, 状态: RUNNING")
            
            # 等待指定时间
            if delay > 0:
                time.sleep(delay)
            
            # 检查进程是否仍在运行
            if process.poll() is not None:
                # 进程已退出，读取错误信息
                stdout, stderr = process.communicate()
                error_msg = stderr.decode('utf-8', errors='ignore') if stderr else "Process exited immediately"
                script_info.status = ScriptStatus.FAILED
                script_info.error_message = error_msg
                # 日志：进程启动失败
                self.logger.error(f"[启动脚本失败] 脚本: {script_name}, PID: {process.pid}, 错误: {error_msg}")
                return False, error_msg
            
            # 验证ROS2节点（如果启用）
            if verify_nodes:
                script_info.status = ScriptStatus.RUNNING  # 先标记为运行中
                expected_nodes = self.node_detector.script_node_mapping.get(script_name, [])
                # 日志：节点验证开始
                self.logger.info(f"[节点验证开始] 脚本: {script_name}, 预期节点: {expected_nodes}")
                
                verification_success, found_nodes = self.node_detector.verify_script_nodes(script_name)
                script_info.ros2_nodes = found_nodes
                script_info.verification_time = time.time()
                
                if verification_success:
                    script_info.status = ScriptStatus.VERIFIED
                    # 日志：节点验证成功
                    self.logger.info(f"[节点验证成功] 脚本: {script_name}, 找到节点: {found_nodes}, 状态: VERIFIED")
                else:
                    # 节点验证失败，但进程仍在运行
                    script_info.status = ScriptStatus.RUNNING
                    # 日志：节点验证失败
                    self.logger.warning(f"[节点验证失败] 脚本: {script_name}, 预期节点: {expected_nodes}, 找到节点: {found_nodes}, 状态: RUNNING")
            else:
                script_info.status = ScriptStatus.RUNNING
                
            return True, None
            
        except Exception as e:
            error_msg = f"Failed to start script {script_name}: {str(e)}"
            script_info.status = ScriptStatus.FAILED
            script_info.error_message = error_msg
            self.logger.error(error_msg)
            return False, error_msg
    
    def stop_script(self, script_name: str) -> bool:
        """停止一个脚本"""
        if script_name not in self.scripts:
            return True  # 已经停止
            
        try:
            script_info = self.scripts[script_name]
            pid = script_info.pid if script_info.process else None
            
            # 日志：停止脚本开始
            self.logger.info(f"[停止脚本] 脚本: {script_name}, PID: {pid}")
            
            if script_info.process:
                process = script_info.process
                start_time = time.time()
                
                try:
                    # 获取进程组ID（如果使用了 os.setsid）
                    try:
                        pgid = os.getpgid(process.pid)
                        use_process_group = True
                    except (OSError, ProcessLookupError):
                        # 如果无法获取进程组，说明进程可能已经结束或未使用进程组
                        pgid = None
                        use_process_group = False
                    
                    # 方法1: 如果使用了进程组，终止整个进程组（包括所有子进程）
                    if use_process_group and pgid:
                        self.logger.debug(f"[停止脚本] 使用进程组终止，PGID: {pgid}")
                        try:
                            # 向整个进程组发送 SIGTERM
                            os.killpg(pgid, signal.SIGTERM)
                        except (OSError, ProcessLookupError) as e:
                            self.logger.warning(f"[停止脚本] 进程组终止失败: {e}，尝试直接终止进程")
                            process.terminate()
                    else:
                        # 方法2: 直接终止进程
                        process.terminate()
                    
                    # 等待进程结束，最多等待5秒
                    try:
                        process.wait(timeout=5)
                        stop_method = "正常终止"
                    except subprocess.TimeoutExpired:
                        # 如果5秒内没有结束，强制杀死
                        self.logger.warning(f"[停止脚本] 进程未在5秒内结束，强制杀死")
                        if use_process_group and pgid:
                            try:
                                # 向整个进程组发送 SIGKILL
                                os.killpg(pgid, signal.SIGKILL)
                            except (OSError, ProcessLookupError):
                                # 如果进程组已不存在，直接杀死进程
                                try:
                                    process.kill()
                                except:
                                    pass
                        else:
                            process.kill()
                        
                        # 等待进程完全结束
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            self.logger.error(f"[停止脚本] 强制杀死后进程仍未结束")
                        
                        stop_method = "强制杀死"
                    
                    elapsed_time = time.time() - start_time
                    # 日志：停止脚本完成
                    self.logger.info(f"[停止脚本完成] 脚本: {script_name}, PID: {pid}, 方式: {stop_method}, 耗时: {elapsed_time:.2f}秒")
                    
                except ProcessLookupError:
                    # 进程已经不存在
                    self.logger.info(f"[停止脚本] 进程 {pid} 已不存在，可能已自行退出")
                except Exception as e:
                    self.logger.error(f"[停止脚本] 停止进程时发生异常: {e}")
                    # 尝试最后的强制终止
                    try:
                        if use_process_group and pgid:
                            os.killpg(pgid, signal.SIGKILL)
                        else:
                            process.kill()
                    except:
                        pass
            
            script_info.status = ScriptStatus.STOPPED
            script_info.process = None
            script_info.pid = None
            script_info.is_communicated = True  # 标记为已清理
            script_info.last_check_time = None
            
            # 兼容旧接口
            if script_name in self.processes:
                del self.processes[script_name]
            
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to stop script {script_name}: {e}")
            if script_name in self.scripts:
                self.scripts[script_name].status = ScriptStatus.FAILED
                self.scripts[script_name].error_message = str(e)
            return False
    
    def stop_all(self) -> None:
        """停止所有脚本"""
        script_names = list(self.processes.keys())
        # 日志：停止所有脚本
        self.logger.info(f"[停止所有脚本] 脚本数量: {len(script_names)}, 脚本列表: {script_names}")
        
        if not script_names:
            self.logger.info("[停止所有脚本] 没有运行中的脚本")
            return
        
        # 停止所有脚本
        for script_name in script_names:
            try:
                self.stop_script(script_name)
            except Exception as e:
                self.logger.error(f"[停止所有脚本] 停止脚本 {script_name} 时出错: {e}")
        
        # 等待一小段时间，确保所有进程都已终止
        time.sleep(0.5)
        
        # 检查是否还有残留进程
        remaining = [name for name in script_names if name in self.processes]
        if remaining:
            self.logger.warning(f"[停止所有脚本] 以下脚本可能未完全停止: {remaining}")
        else:
            self.logger.info("[停止所有脚本] 所有脚本已停止")
    
    def is_running(self, script_name: str) -> bool:
        """检查脚本是否在运行"""
        if script_name not in self.scripts:
            return False
        
        script_info = self.scripts[script_name]
        if script_info.process:
            returncode = script_info.process.poll()
            is_alive = returncode is None
            
            if not is_alive:
                # 进程已退出，处理退出
                self._handle_process_exit(script_name, script_info, returncode)
            
            return is_alive
        return False
    
    def get_running_scripts(self) -> List[str]:
        """获取所有正在运行的脚本列表"""
        running = []
        for script_name, script_info in list(self.scripts.items()):
            if script_info.process:
                returncode = script_info.process.poll()
                if returncode is None:
                    # 进程正在运行
                    running.append(script_name)
                    script_info.last_check_time = time.time()
                else:
                    # 进程已退出，处理退出
                    self._handle_process_exit(script_name, script_info, returncode)
            else:
                # 没有进程对象，但状态不是 STOPPED，可能是异常情况
                if script_info.status not in [ScriptStatus.STOPPED, ScriptStatus.FAILED, ScriptStatus.NOT_STARTED]:
                    self.logger.warning(f"[进程管理] 脚本 {script_name} 没有进程对象但状态为 {script_info.status}")
        return running
    
    def _handle_process_exit(self, script_name: str, script_info: ScriptInfo, returncode: int) -> None:
        """处理进程退出（正常或异常）
        
        Args:
            script_name: 脚本名称
            script_info: 脚本信息对象
            returncode: 进程退出码（None表示仍在运行）
        """
        # 避免重复处理
        if script_info.is_communicated:
            return
        
        try:
            # 读取进程输出（避免僵尸进程）
            try:
                stdout, stderr = script_info.process.communicate(timeout=1.0)
                stderr_text = stderr.decode('utf-8', errors='ignore') if stderr else ""
                stdout_text = stdout.decode('utf-8', errors='ignore') if stdout else ""
            except subprocess.TimeoutExpired:
                # 如果读取超时，强制终止
                try:
                    script_info.process.kill()
                    stdout, stderr = script_info.process.communicate()
                    stderr_text = stderr.decode('utf-8', errors='ignore') if stderr else ""
                    stdout_text = stdout.decode('utf-8', errors='ignore') if stdout else ""
                except:
                    stderr_text = "Failed to read process output"
                    stdout_text = ""
            except Exception as e:
                stderr_text = f"Error reading process output: {str(e)}"
                stdout_text = ""
            
            # 记录退出码
            script_info.exit_code = returncode
            script_info.is_communicated = True
            
            # 根据退出码判断退出原因
            if returncode == 0:
                # 正常退出
                if script_info.status not in [ScriptStatus.STOPPED, ScriptStatus.SUCCESS]:
                    script_info.status = ScriptStatus.FAILED
                    script_info.error_message = "Process exited normally but status was not updated"
                    self.logger.warning(f"[进程管理] 脚本 {script_name} 正常退出但状态异常")
            else:
                # 异常退出
                script_info.status = ScriptStatus.FAILED
                error_msg = stderr_text.strip() if stderr_text else f"Process exited with code {returncode}"
                script_info.error_message = error_msg
                self.logger.error(f"[进程管理] 脚本 {script_name} 异常退出，退出码: {returncode}, 错误: {error_msg}")
            
            # 清理进程对象
            script_info.process = None
            script_info.pid = None
            
            # 从兼容接口中删除
            if script_name in self.processes:
                del self.processes[script_name]
                
        except Exception as e:
            self.logger.error(f"[进程管理] 处理进程退出时出错 {script_name}: {e}")
            # 即使出错也要标记为已处理
            script_info.is_communicated = True
            script_info.process = None
            script_info.pid = None
    
    def _check_process_health(self, script_name: str, script_info: ScriptInfo) -> bool:
        """检查进程健康状态
        
        Args:
            script_name: 脚本名称
            script_info: 脚本信息对象
            
        Returns:
            bool: 进程是否健康
        """
        if not script_info.process:
            return False
        
        # 检查进程是否仍在运行
        returncode = script_info.process.poll()
        if returncode is not None:
            # 进程已退出
            self._handle_process_exit(script_name, script_info, returncode)
            return False
        
        # 检查是否超时（长时间无响应）
        current_time = time.time()
        if script_info.last_check_time:
            time_since_check = current_time - script_info.last_check_time
            if time_since_check > self.process_timeout:
                self.logger.warning(
                    f"[进程管理] 脚本 {script_name} 可能卡死，"
                    f"超过 {self.process_timeout} 秒无响应"
                )
                # 可以选择终止或仅记录警告
                # 这里仅记录警告，不自动终止（可能需要人工干预）
        
        script_info.last_check_time = current_time
        return True
    
    def _start_process_monitor(self) -> None:
        """启动进程监控线程"""
        if self._monitor_running:
            return
        
        self._monitor_running = True
        self._monitor_thread = threading.Thread(
            target=self._monitor_processes,
            daemon=True,
            name="ProcessMonitor"
        )
        self._monitor_thread.start()
        self.logger.info(f"[进程管理] 进程监控线程已启动，检查间隔: {self.monitor_interval}秒")
    
    def _monitor_processes(self) -> None:
        """后台监控线程：定期检查所有进程的状态"""
        while self._monitor_running:
            try:
                # 检查所有脚本的进程状态
                for script_name, script_info in list(self.scripts.items()):
                    if script_info.process:
                        # 检查进程健康状态
                        self._check_process_health(script_name, script_info)
                
                # 等待下次检查
                time.sleep(self.monitor_interval)
                
            except Exception as e:
                self.logger.error(f"[进程管理] 监控线程出错: {e}")
                time.sleep(self.monitor_interval)
    
    def stop_monitor(self) -> None:
        """停止进程监控线程"""
        self._monitor_running = False
        if self._monitor_thread and self._monitor_thread.is_alive():
            self._monitor_thread.join(timeout=2)
            self.logger.info("[进程管理] 进程监控线程已停止")
    
    def report_node_feedback(self, script_name: str, node_name: str, 
                             status: str, message: str = "", 
                             result: Optional[bool] = None, 
                             data: Optional[Dict] = None) -> bool:
        """接收节点主动反馈的执行结果
        
        Args:
            script_name: 脚本名称
            node_name: ROS2节点名称
            status: 状态 (running/success/failed/warning)
            message: 状态消息
            result: 执行结果 (True/False/None)
            data: 额外的数据
            
        Returns:
            bool: 是否成功记录反馈
        """
        if script_name not in self.scripts:
            self.logger.warning(f"Received feedback for unknown script: {script_name}")
            return False
        
        script_info = self.scripts[script_name]
        script_info.node_feedback = {
            "node_name": node_name,
            "status": status,
            "message": message,
            "result": result,
            "data": data or {},
            "timestamp": time.time()
        }
        script_info.last_feedback_time = time.time()
        
        # 根据反馈更新脚本状态
        if status == "success" and result is True:
            script_info.status = ScriptStatus.SUCCESS
            self.logger.info(f"Node {node_name} reported success: {message}")
        elif status == "failed" or result is False:
            script_info.status = ScriptStatus.FAILED
            script_info.error_message = message
            self.logger.error(f"Node {node_name} reported failure: {message}")
        elif status == "running" or status == "executing":
            script_info.status = ScriptStatus.EXECUTING
            self.logger.info(f"Node {node_name} is executing: {message}")
        elif status == "warning":
            self.logger.warning(f"Node {node_name} warning: {message}")
        
        return True
    
    def get_script_status(self, script_name: str) -> Optional[Dict]:
        """获取脚本的详细状态"""
        if script_name not in self.scripts:
            return None
        
        script_info = self.scripts[script_name]
        return {
            "name": script_info.name,
            "status": script_info.status.value,
            "pid": script_info.pid,
            "start_time": script_info.start_time,
            "error_message": script_info.error_message,
            "ros2_nodes": script_info.ros2_nodes or [],
            "verification_time": script_info.verification_time,
            "is_running": self.is_running(script_name),
            "node_feedback": script_info.node_feedback,  # 节点主动反馈
            "last_feedback_time": script_info.last_feedback_time,
            # 进程管理信息
            "exit_code": script_info.exit_code,  # 进程退出码
            "last_check_time": script_info.last_check_time,  # 最后检查时间
            "is_communicated": script_info.is_communicated,  # 是否已清理资源
            "uptime": time.time() - script_info.start_time if script_info.start_time else None  # 运行时长（秒）
        }
    
    def get_all_scripts_status(self) -> Dict[str, Dict]:
        """获取所有脚本的状态"""
        return {name: self.get_script_status(name) for name in self.scripts.keys()}


# ----------------------------

# 2. RobotFSM with Script Control - 带脚本控制的状态机

# ----------------------------

class RobotFSM:

    states = ['idle', 'localizing', 'navigating', 'charging', 'emergency_stop']

    def __init__(self, script_manager: Optional[ScriptManager] = None):

        self.machine = Machine(

            model=self,

            states=RobotFSM.states,

            initial='idle',

            send_event=True

        )

        # 脚本管理器
        self.script_manager = script_manager or ScriptManager()
        
        # 定义状态与脚本的映射关系
        # 每个状态需要启动的脚本列表（脚本名, 延时秒数）
        self.state_scripts = {
            'idle': [],  # 空闲状态不启动任何脚本
            'localizing': [
                ('rslidar_start.sh', 2),
                ('rs_convert.sh', 2),
                ('imu_start.sh', 5),
                ('fastlio_start.sh', 3),
            ],
            'navigating': [
                # 导航状态需要定位的所有脚本 + 导航相关脚本
                ('rslidar_start.sh', 2),
                ('rs_convert.sh', 2),
                ('imu_start.sh', 6),
                ('fastlio_start.sh', 3),
                ('rtabmap_start.sh', 3),
                ('akm_car_start.sh', 4),
                ('frmax_start.sh', 2),
            ],
            'charging': [
                # 充电状态只需要基础传感器
                ('rslidar_start.sh', 2),
                ('imu_start.sh', 5),
            ],
            'emergency_stop': [],  # 紧急停止时停止所有脚本
        }

        # 添加转换（根据你的实际逻辑调整）

        self.machine.add_transition('start_localize', 'idle', 'localizing', 
                                   after='_on_enter_localizing')

        self.machine.add_transition('start_navigate', 'localizing', 'navigating',
                                   after='_on_enter_navigating')

        self.machine.add_transition('need_charge', '*', 'charging',
                                   after='_on_enter_charging')

        self.machine.add_transition('resume_work', 'charging', 'localizing',
                                   after='_on_enter_localizing')

        self.machine.add_transition('trigger_emergency', '*', 'emergency_stop',
                                   after='_on_enter_emergency_stop')

        self.machine.add_transition('reset_emergency', 'emergency_stop', 'idle',
                                   after='_on_enter_idle')


        self.battery_level = 100
        
        # 电池模拟配置（用于调试，可调整耗电速度）
        self.battery_drain_interval = 10.0  # 耗电检查间隔（秒），默认10秒
        self.battery_drain_rate = 0.5  # 每次耗电量（%），默认0.5%
        self.battery_charge_rate = 2.0  # 每次充电量（%），默认2%

        self.status_message = "System ready"
        
        # 日志设置
        logging.basicConfig(level=logging.INFO)
        self.logger = logging.getLogger(__name__)
    
    def _on_enter_idle(self, event):
        """进入空闲状态时的回调"""
        # 日志：状态转换
        self.logger.info(f"[状态转换] 进入状态: idle, 触发: {event.event.name if hasattr(event, 'event') else 'unknown'}")
        self.script_manager.stop_all()
        self.status_message = "System idle, all modules stopped"
    
    def _on_enter_localizing(self, event):
        """进入定位状态时的回调"""
        # 日志：状态转换
        trigger_name = event.event.name if hasattr(event, 'event') else 'unknown'
        self.logger.info(f"[状态转换] 进入状态: localizing, 触发: {trigger_name}, 当前状态: {self.state}")
        
        # 避免重复启动（如果已经在 localizing 状态且脚本已运行）
        if self.status_message.startswith("Started") and "localizing" in self.status_message.lower():
            self.logger.debug("[状态转换] 已在 localizing 状态且脚本运行中，跳过重启")
            return
        
        self._start_scripts_for_state('localizing')
        self.status_message = "Starting localization modules"
    
    def _on_enter_navigating(self, event):
        """进入导航状态时的回调"""
        # 日志：状态转换
        trigger_name = event.event.name if hasattr(event, 'event') else 'unknown'
        self.logger.info(f"[状态转换] 进入状态: navigating, 触发: {trigger_name}, 当前状态: {self.state}")
        
        # 避免重复启动（如果已经在 navigating 状态且脚本已运行）
        if self.status_message.startswith("Started") and "navigating" in self.status_message.lower():
            self.logger.debug("[状态转换] 已在 navigating 状态且脚本运行中，跳过重启")
            return
        
        self._start_scripts_for_state('navigating')
        self.status_message = "Starting navigation modules"
    
    def _on_enter_charging(self, event):
        """进入充电状态时的回调"""
        # 日志：状态转换
        trigger_name = event.event.name if hasattr(event, 'event') else 'unknown'
        self.logger.info(f"[状态转换] 进入状态: charging, 触发: {trigger_name}, 当前状态: {self.state}, 电量: {self.battery_level}%")
        
        # 避免重复启动（如果已经在 charging 状态且脚本已运行）
        if self.status_message.startswith("Started") and "charging" in self.status_message.lower():
            self.logger.debug("[状态转换] 已在 charging 状态且脚本运行中，跳过重启")
            return
        
        self._start_scripts_for_state('charging')
        self.status_message = "Entering charging mode"
    
    def _on_enter_emergency_stop(self, event):
        """进入紧急停止状态时的回调"""
        # 日志：状态转换（紧急停止）
        trigger_name = event.event.name if hasattr(event, 'event') else 'unknown'
        self.logger.warning(f"[状态转换] [紧急停止] 进入状态: emergency_stop, 触发: {trigger_name}, 当前状态: {self.state}")
        self.script_manager.stop_all()
        self.status_message = "EMERGENCY STOP - All modules stopped"
    
    def _start_scripts_for_state(self, state: str):
        """为指定状态启动对应的脚本，记录启动结果"""
        scripts = self.state_scripts.get(state, [])
        
        # 日志：开始为状态启动脚本
        required_scripts = {script_name for script_name, _ in scripts}
        running_scripts = set(self.script_manager.get_running_scripts())
        self.logger.info(f"[状态脚本启动] 状态: {state}, 需要脚本: {required_scripts}, 当前运行: {running_scripts}")
        
        # 找出需要停止的脚本（当前运行但新状态不需要的）
        scripts_to_stop = running_scripts - required_scripts
        
        # 停止不需要的脚本
        if scripts_to_stop:
            self.logger.info(f"[状态脚本启动] 停止不需要的脚本: {scripts_to_stop}")
            for script_name in scripts_to_stop:
                self.script_manager.stop_script(script_name)
            time.sleep(1)  # 等待进程完全停止
        
        # 记录启动结果
        script_results = []
        
        # 启动新状态需要的脚本（如果还没有运行）
        for script_name, delay in scripts:
            # 检查脚本是否已经在运行
            if script_name in running_scripts:
                self.logger.info(f"[状态脚本启动] 脚本: {script_name}, 状态: 已运行，跳过启动")
                script_status = self.script_manager.get_script_status(script_name)
                status_value = script_status['status'] if script_status else 'unknown'
                script_results.append({"script": script_name, "status": "already_running", "details": status_value})
            else:
                # 脚本未运行，启动它
                success, error_msg = self.script_manager.start_script(script_name, delay, verify_nodes=True)
                if success:
                    script_status = self.script_manager.get_script_status(script_name)
                    status_value = script_status['status'] if script_status else 'unknown'
                    script_results.append({"script": script_name, "status": "success", "details": status_value})
                else:
                    self.logger.warning(f"[状态脚本启动] 脚本: {script_name}, 状态: 启动失败, 错误: {error_msg}")
                    script_results.append({"script": script_name, "status": "failed", "error": error_msg})
        
        # 更新状态消息，包含启动结果摘要
        success_count = sum(1 for r in script_results if r["status"] in ["success", "already_running"])
        failed_count = sum(1 for r in script_results if r["status"] == "failed")
        already_running_count = sum(1 for r in script_results if r["status"] == "already_running")
        total_count = len(script_results)
        self.status_message = f"Started {success_count}/{total_count} scripts for {state}"
        
        # 日志：脚本启动结果汇总
        self.logger.info(f"[状态脚本启动完成] 状态: {state}, 总数: {total_count}, 成功: {success_count}, 失败: {failed_count}, 已运行: {already_running_count}")
        
        # 如果有失败的脚本，记录详细信息
        failed_scripts = [r for r in script_results if r["status"] == "failed"]
        if failed_scripts:
            self.logger.error(f"[状态脚本启动] 失败的脚本: {[r['script'] for r in failed_scripts]}")


    def get_state(self):

        return self.state


    def simulate_battery_drain(self):

        """模拟电量下降（后台线程）"""

        last_state = None  # 记录上次状态，避免重复转换
        
        while True:

            current_state = self.state
            old_battery = self.battery_level
            
            if current_state in ['navigating', 'localizing']:

                self.battery_level = max(0, self.battery_level - self.battery_drain_rate)
                # 日志：电池电量变化
                if int(self.battery_level) % 10 == 0 or self.battery_level <= 25:  # 每10%或低于25%时记录
                    self.logger.debug(f"[电池模拟] 状态: {current_state}, 电量: {old_battery:.1f}% -> {self.battery_level:.1f}% (-{self.battery_drain_rate}%)")

                if self.battery_level <= 20:
                    # 只有在不是 charging 状态时才转换
                    if current_state != 'charging':
                        self.logger.warning(f"[电池模拟] 电量过低: {self.battery_level:.1f}%, 触发充电")
                        self.need_charge()
                        self.status_message = "Low battery, going to charge"
                        last_state = current_state

            elif current_state == 'charging':

                self.battery_level = min(100, self.battery_level + self.battery_charge_rate)
                # 日志：电池电量变化
                if int(self.battery_level) % 10 == 0 or self.battery_level >= 75:  # 每10%或高于75%时记录
                    self.logger.debug(f"[电池模拟] 状态: {current_state}, 电量: {old_battery:.1f}% -> {self.battery_level:.1f}% (+{self.battery_charge_rate}%)")

                if self.battery_level >= 80:
                    # 只有在不是 localizing 状态时才转换
                    if current_state != 'localizing':
                        self.logger.info(f"[电池模拟] 电量充足: {self.battery_level:.1f}%, 恢复工作")
                        self.resume_work()
                        self.status_message = "Charged, resuming work"
                        last_state = current_state

            time.sleep(self.battery_drain_interval)


# ----------------------------

# 3. 创建全局 FSM 实例（带脚本管理）

# ----------------------------

# 创建脚本管理器
script_manager = ScriptManager(script_dir=".")
script_manager.logger.info("[系统初始化] ScriptManager 创建完成")

# 创建状态机实例，传入脚本管理器
robot_fsm = RobotFSM(script_manager=script_manager)
robot_fsm.logger.info("[系统初始化] RobotFSM 创建完成，初始状态: idle")

# 启动电池模拟线程
battery_thread = threading.Thread(target=robot_fsm.simulate_battery_drain, daemon=True)
battery_thread.start()
robot_fsm.logger.info("[系统初始化] 电池模拟线程启动，初始电量: 100%")


# ----------------------------

# 4. 定义 FastAPI 应用

# ----------------------------

app = FastAPI(title="Robot FSM API", version="1.0")


class CommandRequest(BaseModel):

    command: str  # e.g., "start_localize", "trigger_emergency"


@app.get("/health")

def health_check():

    return {"status": "ok", "service": "robot-fsm-api"}


@app.get("/state")

def get_state():

    return {

        "current_state": robot_fsm.get_state(),

        "battery_level": robot_fsm.battery_level,

        "status_message": robot_fsm.status_message,
        
        "running_scripts": robot_fsm.script_manager.get_running_scripts(),
        
        "scripts_status": robot_fsm.script_manager.get_all_scripts_status()

    }


@app.post("/command")

def send_command(request: CommandRequest):

    cmd = request.command
    current_state = robot_fsm.get_state()
    
    # 日志：API 命令接收
    robot_fsm.logger.info(f"[API命令] 接收命令: {cmd}, 当前状态: {current_state}")

    valid_commands = [

        'start_localize', 'start_navigate', 'trigger_emergency',

        'reset_emergency', 'need_charge', 'resume_work'

    ]

    if cmd not in valid_commands:
        robot_fsm.logger.warning(f"[API命令] 无效命令: {cmd}, 有效命令: {valid_commands}")
        raise HTTPException(status_code=400, detail=f"Invalid command. Use one of: {valid_commands}")


    try:

        # 动态调用方法

        method = getattr(robot_fsm, cmd)

        method()
        
        new_state = robot_fsm.get_state()
        running_scripts = robot_fsm.script_manager.get_running_scripts()
        
        # 日志：API 命令执行结果
        robot_fsm.logger.info(f"[API命令] 命令执行成功: {cmd}, 新状态: {new_state}, 运行脚本数: {len(running_scripts)}")

        return {
            "status": "success", 
            "new_state": new_state,
            "running_scripts": running_scripts
        }

    except Exception as e:
        # 日志：API 命令执行异常
        robot_fsm.logger.error(f"[API命令] 命令执行失败: {cmd}, 错误: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/scripts/running")
def get_running_scripts():
    """获取当前正在运行的脚本列表"""
    return {
        "running_scripts": robot_fsm.script_manager.get_running_scripts(),
        "count": len(robot_fsm.script_manager.get_running_scripts())
    }


@app.post("/scripts/{script_name}/stop")
def stop_script(script_name: str):
    """手动停止指定脚本"""
    success = robot_fsm.script_manager.stop_script(script_name)
    if success:
        return {"status": "success", "message": f"Stopped {script_name}"}
    else:
        raise HTTPException(status_code=404, detail=f"Script {script_name} not found or already stopped")


@app.get("/scripts/{script_name}/status")
def get_script_status(script_name: str):
    """获取指定脚本的详细状态"""
    status = robot_fsm.script_manager.get_script_status(script_name)
    if status is None:
        raise HTTPException(status_code=404, detail=f"Script {script_name} not found")
    return status


# ----------------------------

# 6. Node Feedback API - 节点主动反馈接口

# ----------------------------

class NodeFeedbackRequest(BaseModel):
    """节点反馈请求模型"""
    script_name: str  # 脚本名称
    node_name: str  # ROS2节点名称
    status: str  # 状态: running/success/failed/warning
    message: str = ""  # 状态消息
    result: Optional[bool] = None  # 执行结果: True/False/None
    data: Optional[Dict] = None  # 额外的数据


@app.post("/nodes/feedback")
def report_node_feedback(feedback: NodeFeedbackRequest):
    """接收ROS2节点主动反馈的执行结果
    
    节点可以通过此API向状态机报告：
    - 节点启动成功/失败
    - 任务执行成功/失败
    - 执行进度
    - 错误信息
    
    示例：
    ```python
    import requests
    # 节点启动成功
    requests.post("http://localhost:8000/nodes/feedback", json={
        "script_name": "fastlio_start.sh",
        "node_name": "fast_lio",
        "status": "running",
        "message": "Fast-LIO initialized successfully"
    })
    
    # 任务执行成功
    requests.post("http://localhost:8000/nodes/feedback", json={
        "script_name": "fastlio_start.sh",
        "node_name": "fast_lio",
        "status": "success",
        "message": "Localization completed",
        "result": True
    })
    
    # 执行失败
    requests.post("http://localhost:8000/nodes/feedback", json={
        "script_name": "fastlio_start.sh",
        "node_name": "fast_lio",
        "status": "failed",
        "message": "Failed to initialize IMU",
        "result": False
    })
    ```
    """
    # 日志：节点反馈接收
    robot_fsm.logger.info(f"[节点反馈] 接收反馈 - 脚本: {feedback.script_name}, 节点: {feedback.node_name}, 状态: {feedback.status}, 消息: {feedback.message}")
    
    try:
        success = robot_fsm.script_manager.report_node_feedback(
            script_name=feedback.script_name,
            node_name=feedback.node_name,
            status=feedback.status,
            message=feedback.message,
            result=feedback.result,
            data=feedback.data
        )
        
        if success:
            # 根据反馈结果，状态机可以做出响应
            if feedback.status == "failed" and feedback.result is False:
                # 节点执行失败，状态机可以触发相应处理
                robot_fsm.logger.warning(
                    f"[节点反馈] 节点 {feedback.node_name} 报告失败，考虑紧急停止或恢复"
                )
                # 可以根据需要触发紧急停止或恢复流程
                # robot_fsm.trigger_emergency()  # 可选
            
            # 日志：节点反馈处理结果
            robot_fsm.logger.info(f"[节点反馈] 反馈处理成功 - 脚本: {feedback.script_name}, 节点: {feedback.node_name}")
            
            return {
                "status": "success",
                "message": f"Feedback received from {feedback.node_name}",
                "script_status": robot_fsm.script_manager.get_script_status(feedback.script_name)
            }
        else:
            robot_fsm.logger.warning(f"[节点反馈] 脚本未找到: {feedback.script_name}")
            raise HTTPException(
                status_code=404, 
                detail=f"Script {feedback.script_name} not found"
            )
            
    except Exception as e:
        # 日志：节点反馈处理异常
        robot_fsm.logger.error(f"[节点反馈] 反馈处理失败 - 脚本: {feedback.script_name}, 错误: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/nodes/feedback/{script_name}")
def get_node_feedback(script_name: str):
    """获取指定脚本的节点反馈信息"""
    status = robot_fsm.script_manager.get_script_status(script_name)
    if status is None:
        raise HTTPException(status_code=404, detail=f"Script {script_name} not found")
    
    return {
        "script_name": script_name,
        "node_feedback": status.get("node_feedback"),
        "last_feedback_time": status.get("last_feedback_time")
    }


# ----------------------------

# 5. systemd 集成支持（可选）

# ----------------------------
if __name__ == "__main__":
    import uvicorn
    from datetime import datetime
    
    # 日志：服务启动信息
    print("=" * 60)
    print(f"Robot FSM API Service Starting...")
    print(f"启动时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Python版本: {sys.version.split()[0]}")
    print(f"工作目录: {os.getcwd()}")
    print(f"服务地址: http://0.0.0.0:8000")
    print("=" * 60)
    
    # 设置日志
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    logger = logging.getLogger(__name__)
    logger.info("[服务启动] Robot FSM API Service 正在启动...")

    try:
        from systemd._daemon import notify
        notify("READY=1")
        logger.info("[服务启动] systemd 通知已发送")
    except Exception:
        logger.debug("[服务启动] systemd 通知失败（可能不在 systemd 环境中）")

    logger.info("[服务启动] 启动 Uvicorn 服务器...")
    uvicorn.run(app, host="0.0.0.0", port=8000)

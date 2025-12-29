# status_control_server.py
# 巡逻服务 - 独立服务，端口 8082

import sys
import os
import time
import logging
import subprocess
import signal
import psutil
from pathlib import Path
from typing import Dict, Optional, List, Tuple
from datetime import datetime

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ----------------------------
# FastAPI 应用初始化
# ----------------------------

app = FastAPI(title="Status Control Server", version="1.0.0")

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://evaluation.rceid.com:8184"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------------------------
# 巡逻脚本管理器
# ----------------------------

class PatrolScriptManager:
    """管理巡逻脚本的启动和停止（直接执行 all_bringup_car_submap.sh）"""
    
    def __init__(self, script_dir: str = ".", bringup_script: str = "all_bringup_car_submap.sh"):
        self.script_dir = Path(script_dir)
        self.bringup_script_path = self.script_dir / bringup_script
        self.logger = logging.getLogger(__name__)
        
        # 巡逻状态
        self.is_running = False
        self.start_time: Optional[float] = None
        self.direct_process: Optional[subprocess.Popen] = None  # 直接执行 all_bringup_car_submap.sh 的进程
        
        self.logger.info(f"[巡逻管理] 初始化完成，脚本路径: {self.bringup_script_path}")
    
    def _get_all_child_processes(self, pid: int) -> List[int]:
        """
        获取指定进程的所有子进程（递归）
        
        Args:
            pid: 父进程ID
        
        Returns:
            List[int]: 所有子进程的PID列表
        """
        child_pids = []
        try:
            parent = psutil.Process(pid)
            children = parent.children(recursive=True)
            child_pids = [child.pid for child in children]
            self.logger.debug(f"[进程追踪] PID {pid} 的子进程: {child_pids}")
        except psutil.NoSuchProcess:
            self.logger.warning(f"[进程追踪] 进程 {pid} 不存在")
        except Exception as e:
            self.logger.error(f"[进程追踪] 获取子进程失败: {e}")
        return child_pids
    
    def _kill_process_tree(self, pid: int) -> List[int]:
        """
        彻底终止进程树（包括所有子进程和孙进程）
        使用进程组和递归终止确保所有进程都被终止
        
        Args:
            pid: 根进程ID
        
        Returns:
            List[int]: 已终止的进程PID列表
        """
        killed_pids = []
        try:
            # 获取进程组ID
            try:
                pgid = os.getpgid(pid)
                self.logger.debug(f"[进程树终止] PID {pid} 的进程组ID: {pgid}")
            except ProcessLookupError:
                self.logger.warning(f"[进程树终止] 无法获取进程组ID，进程可能已不存在")
                return killed_pids
            
            # 第一步：获取所有子进程（在终止前获取，避免遗漏）
            all_child_pids = self._get_all_child_processes(pid)
            all_pids = [pid] + all_child_pids
            self.logger.info(f"[进程树终止] 需要终止的进程列表: {all_pids}")
            
            # 第二步：先终止所有子进程（从叶子节点开始）
            # 这样可以避免子进程变成孤儿进程
            for child_pid in reversed(all_child_pids):  # 从最深层开始
                try:
                    child_process = psutil.Process(child_pid)
                    if child_process.is_running():
                        # 获取该子进程的所有子进程（递归终止）
                        grandchild_pids = self._get_all_child_processes(child_pid)
                        for grandchild_pid in reversed(grandchild_pids):
                            try:
                                grandchild_process = psutil.Process(grandchild_pid)
                                if grandchild_process.is_running():
                                    grandchild_process.terminate()
                                    killed_pids.append(grandchild_pid)
                                    self.logger.debug(f"[进程树终止] 已终止孙进程 {grandchild_pid}")
                            except (psutil.NoSuchProcess, psutil.AccessDenied):
                                pass
                        
                        # 终止子进程本身
                        child_process.terminate()
                        killed_pids.append(child_pid)
                        self.logger.debug(f"[进程树终止] 已终止子进程 {child_pid}")
                except (psutil.NoSuchProcess, psutil.AccessDenied) as e:
                    self.logger.debug(f"[进程树终止] 无法终止子进程 {child_pid}: {e}")
            
            # 第三步：等待子进程结束
            time.sleep(0.3)
            
            # 第四步：强制终止仍在运行的子进程
            for child_pid in all_child_pids:
                try:
                    child_process = psutil.Process(child_pid)
                    if child_process.is_running():
                        child_process.kill()
                        self.logger.debug(f"[进程树终止] 强制终止子进程 {child_pid}")
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            
            # 第五步：终止主进程
            try:
                main_process = psutil.Process(pid)
                if main_process.is_running():
                    main_process.terminate()
                    killed_pids.append(pid)
                    self.logger.debug(f"[进程树终止] 已终止主进程 {pid}")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            
            # 第六步：使用进程组终止（作为最后手段）
            try:
                # 向整个进程组发送 SIGTERM
                os.killpg(pgid, signal.SIGTERM)
                self.logger.debug(f"[进程树终止] 已向进程组 {pgid} 发送 SIGTERM")
                time.sleep(0.5)
                
                # 如果还有进程在运行，发送 SIGKILL
                try:
                    os.killpg(pgid, signal.SIGKILL)
                    self.logger.debug(f"[进程树终止] 已向进程组 {pgid} 发送 SIGKILL")
                except ProcessLookupError:
                    pass  # 进程组已不存在
            except ProcessLookupError:
                self.logger.debug(f"[进程树终止] 进程组 {pgid} 不存在")
            except Exception as e:
                self.logger.warning(f"[进程树终止] 终止进程组失败: {e}")
            
            self.logger.info(f"[进程树终止] 已终止 {len(killed_pids)} 个进程")
            
        except Exception as e:
            self.logger.error(f"[进程树终止] 终止进程树失败: {e}", exc_info=True)
        
        return killed_pids
    
    def _cleanup_orphaned_ros2_nodes(self):
        """
        清理可能遗留的 ROS2 节点进程
        这些进程可能是由脚本启动的，但父进程已经终止，变成了孤儿进程
        
        策略：
        1. 查找所有包含 ROS2 相关关键词的进程
        2. 检查它们的父进程链，如果父进程链中没有 all_bringup_car_submap.sh 或 gnome-terminal，则可能是孤儿进程
        3. 终止这些孤儿进程
        """
        try:
            # 查找所有可能的 ROS2 节点进程
            # 常见的 ROS2 节点进程特征：
            ros2_keywords = [
                'ros2', 'ros', 'fast_lio', 'rslidar', 'rtabmap', 
                'submap_car', 'utmtransformer', 'frmax', 'imu', 'rs_convert',
                'fastlio', 'rtabmap', 'submap', 'utm', 'frmax'
            ]
            
            # 记录 all_bringup_car_submap.sh 启动的脚本名称
            # 这些脚本名称用于识别相关的 ROS2 节点进程
            script_names = ['rslidar', 'rs_convert', 'imu', 'fastlio', 'utmtransformer', 'submap_car', 'frmax']
            
            orphaned_pids = []
            for proc in psutil.process_iter(['pid', 'name', 'cmdline', 'ppid']):
                try:
                    proc_info = proc.info
                    cmdline = ' '.join(proc_info.get('cmdline', []) or [])
                    name = proc_info.get('name', '').lower()
                    pid = proc_info['pid']
                    
                    # 跳过系统进程
                    if pid == 1 or pid < 100:
                        continue
                    
                    # 检查是否包含 ROS2 关键词或脚本名称
                    is_ros2_process = False
                    matched_keyword = None
                    for keyword in ros2_keywords + script_names:
                        if keyword.lower() in name or keyword.lower() in cmdline.lower():
                            is_ros2_process = True
                            matched_keyword = keyword
                            break
                    
                    if is_ros2_process:
                        # 检查父进程链，看是否与 all_bringup_car_submap.sh 相关
                        is_related = False
                        current_pid = pid
                        max_depth = 10  # 最多检查10层父进程
                        depth = 0
                        
                        while current_pid and depth < max_depth:
                            try:
                                current_proc = psutil.Process(current_pid)
                                current_cmdline = ' '.join(current_proc.cmdline() or [])
                                
                                # 如果父进程是 all_bringup_car_submap.sh 或 gnome-terminal，说明是相关的
                                if 'all_bringup_car_submap.sh' in current_cmdline or 'gnome-terminal' in current_cmdline:
                                    is_related = True
                                    break
                                
                                # 检查父进程
                                ppid = current_proc.ppid()
                                if ppid == 1:  # 到达 init 进程
                                    break
                                current_pid = ppid
                                depth += 1
                            except (psutil.NoSuchProcess, psutil.AccessDenied):
                                break
                        
                        # 如果不是相关的进程，且父进程是 init 或其他系统进程，可能是孤儿进程
                        if not is_related:
                            try:
                                proc_obj = psutil.Process(pid)
                                ppid = proc_obj.ppid()
                                if ppid == 1 or ppid < 100:  # 父进程是 init 或系统进程
                                    orphaned_pids.append(pid)
                                    self.logger.info(f"[清理孤儿进程] 发现孤儿进程: PID {pid}, 命令: {cmdline[:100]}, 匹配关键词: {matched_keyword}")
                            except (psutil.NoSuchProcess, psutil.AccessDenied):
                                pass
                
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
                except Exception as e:
                    self.logger.debug(f"[清理孤儿进程] 检查进程失败: {e}")
                    continue
            
            # 终止发现的孤儿进程
            if orphaned_pids:
                self.logger.info(f"[清理孤儿进程] 发现 {len(orphaned_pids)} 个可能的孤儿进程，尝试终止")
                for orphan_pid in orphaned_pids:
                    try:
                        orphan_process = psutil.Process(orphan_pid)
                        if orphan_process.is_running():
                            # 检查权限
                            has_permission, _ = self._check_process_permission(orphan_pid)
                            if has_permission:
                                orphan_process.terminate()
                                self.logger.info(f"[清理孤儿进程] 已终止孤儿进程 PID {orphan_pid}")
                            else:
                                self.logger.warning(f"[清理孤儿进程] 权限不足，无法终止孤儿进程 PID {orphan_pid}")
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                    except Exception as e:
                        self.logger.warning(f"[清理孤儿进程] 终止孤儿进程 {orphan_pid} 失败: {e}")
                
                # 等待进程结束
                time.sleep(0.3)
                
                # 强制终止仍在运行的进程
                for orphan_pid in orphaned_pids:
                    try:
                        orphan_process = psutil.Process(orphan_pid)
                        if orphan_process.is_running():
                            orphan_process.kill()
                            self.logger.info(f"[清理孤儿进程] 强制终止孤儿进程 PID {orphan_pid}")
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
        except Exception as e:
            self.logger.error(f"[清理孤儿进程] 清理孤儿进程失败: {e}", exc_info=True)
    
    def _get_ros2_nodes(self) -> List[str]:
        """
        获取当前运行的 ROS2 节点列表
        
        Returns:
            List[str]: ROS2 节点名称列表
        """
        try:
            # 尝试多种方式加载 ROS2 环境并执行 ros2 node list
            ros2_setup = "/opt/ros/humble/setup.bash"
            ros2_bin = "/opt/ros/humble/bin/ros2"
            
            cmd = None
            if os.path.exists(ros2_setup):
                if os.path.exists(ros2_bin):
                    cmd = f". {ros2_setup} && {ros2_bin} node list"
                else:
                    cmd = f". {ros2_setup} && ros2 node list"
            elif os.path.exists(ros2_bin):
                cmd = f"{ros2_bin} node list"
            else:
                cmd = "ros2 node list"
            
            if cmd:
                result = subprocess.run(
                    ['bash', '-c', cmd] if '&&' in cmd else cmd.split(),
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    env=os.environ.copy()
                )
                
                if result.returncode == 0:
                    nodes = result.stdout.strip().split('\n')
                    # 过滤空行和警告信息
                    nodes = [n.strip() for n in nodes if n.strip() and not n.strip().startswith('WARNING')]
                    self.logger.debug(f"[ROS2节点检测] 找到 {len(nodes)} 个节点: {nodes}")
                    return nodes
                else:
                    self.logger.warning(f"[ROS2节点检测] ros2 node list 执行失败: {result.stderr}")
                    return []
        except subprocess.TimeoutExpired:
            self.logger.warning("[ROS2节点检测] 超时")
            return []
        except FileNotFoundError:
            self.logger.debug("[ROS2节点检测] ros2 命令未找到，跳过节点检测")
            return []
        except Exception as e:
            self.logger.warning(f"[ROS2节点检测] 获取节点列表失败: {e}")
            return []
        
        return []
    
    def _find_processes_by_ros2_nodes(self, node_names: List[str]) -> List[int]:
        """
        根据 ROS2 节点名称查找对应的进程 PID
        
        Args:
            node_names: ROS2 节点名称列表
        
        Returns:
            List[int]: 进程 PID 列表
        """
        found_pids = []
        
        if not node_names:
            return found_pids
        
        # 构建节点名称的关键词列表（用于匹配进程命令行）
        node_keywords = []
        for node_name in node_names:
            # 提取节点名称的关键部分
            node_keywords.append(node_name.lower())
            # 如果节点名称包含下划线，也添加各部分
            if '_' in node_name:
                node_keywords.extend([part.lower() for part in node_name.split('_')])
        
        self.logger.debug(f"[进程查找] 根据节点查找进程，节点: {node_names}, 关键词: {node_keywords}")
        
        for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
            try:
                proc_info = proc.info
                cmdline = ' '.join(proc_info.get('cmdline', []) or [])
                name = proc_info.get('name', '').lower()
                pid = proc_info['pid']
                
                # 跳过系统进程
                if pid == 1 or pid < 100:
                    continue
                
                # 检查进程命令行或名称是否包含节点关键词
                for keyword in node_keywords:
                    if keyword and (keyword in cmdline.lower() or keyword in name):
                        found_pids.append(pid)
                        self.logger.debug(f"[进程查找] 找到进程 PID {pid}，匹配节点关键词: {keyword}, 命令: {cmdline[:100]}")
                        break
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            except Exception as e:
                self.logger.debug(f"[进程查找] 检查进程失败: {e}")
                continue
        
        return found_pids
    
    def _cleanup_ros2_nodes_by_list(self):
        """
        使用 ros2 node list 获取节点列表，然后查找并终止对应的进程
        这是一个更精确的方法，可以确保所有 ROS2 节点都被终止
        """
        try:
            # 获取当前运行的 ROS2 节点列表
            running_nodes = self._get_ros2_nodes()
            
            if not running_nodes:
                self.logger.debug("[ROS2节点清理] 没有运行中的 ROS2 节点")
                return
            
            # 定义需要清理的节点关键词（根据脚本启动的节点）
            # 巡逻模式使用的节点
            patrol_node_keywords = [
                'rslidar', 'rs_converter', 'fast_lio', 'yesense_pub',
                'utmtransformer', 'submap', 'can_control', 'yhs_can'
            ]
            
            # 跟随模式使用的节点
            follow_node_keywords = [
                'rslidar', 'rs_converter', 'fast_lio', 'yesense_pub',
                'rtabmap', 'nav2', 'bt_navigator', 'planner_server',
                'akm', 'can_control', 'yhs_can', 'uwb'
            ]
            
            # 根据当前使用的脚本选择关键词
            script_name = str(self.bringup_script_path.name)
            if 'submap' in script_name:
                node_keywords = patrol_node_keywords
            else:
                node_keywords = follow_node_keywords
            
            # 查找需要清理的节点
            nodes_to_cleanup = []
            for node in running_nodes:
                node_lower = node.lower()
                for keyword in node_keywords:
                    if keyword.lower() in node_lower:
                        nodes_to_cleanup.append(node)
                        self.logger.info(f"[ROS2节点清理] 发现需要清理的节点: {node}")
                        break
            
            if not nodes_to_cleanup:
                self.logger.debug("[ROS2节点清理] 没有需要清理的节点")
                return
            
            # 根据节点名称查找对应的进程
            node_pids = self._find_processes_by_ros2_nodes(nodes_to_cleanup)
            
            if node_pids:
                self.logger.info(f"[ROS2节点清理] 找到 {len(node_pids)} 个与节点相关的进程，开始终止")
                
                # 终止这些进程
                for node_pid in node_pids:
                    try:
                        has_permission, _ = self._check_process_permission(node_pid)
                        if not has_permission:
                            self.logger.warning(f"[ROS2节点清理] 权限不足，无法终止进程 {node_pid}")
                            continue
                        
                        node_process = psutil.Process(node_pid)
                        if node_process.is_running():
                            # 先终止进程及其子进程
                            try:
                                node_process.terminate()
                                self.logger.info(f"[ROS2节点清理] 已发送 SIGTERM 到进程 {node_pid}")
                            except (psutil.NoSuchProcess, psutil.AccessDenied):
                                pass
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                    except Exception as e:
                        self.logger.warning(f"[ROS2节点清理] 终止进程 {node_pid} 失败: {e}")
                
                # 等待进程结束
                time.sleep(0.5)
                
                # 强制终止仍在运行的进程
                for node_pid in node_pids:
                    try:
                        node_process = psutil.Process(node_pid)
                        if node_process.is_running():
                            node_process.kill()
                            self.logger.info(f"[ROS2节点清理] 强制终止进程 {node_pid}")
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                
                # 再次检查节点是否已停止
                time.sleep(0.5)
                remaining_nodes = self._get_ros2_nodes()
                remaining_target_nodes = [n for n in remaining_nodes for kw in node_keywords if kw.lower() in n.lower()]
                
                if remaining_target_nodes:
                    self.logger.warning(f"[ROS2节点清理] 仍有 {len(remaining_target_nodes)} 个节点在运行: {remaining_target_nodes}")
                else:
                    self.logger.info("[ROS2节点清理] 所有相关 ROS2 节点已成功终止")
            else:
                self.logger.warning(f"[ROS2节点清理] 未找到节点对应的进程: {nodes_to_cleanup}")
                
        except Exception as e:
            self.logger.error(f"[ROS2节点清理] 清理 ROS2 节点失败: {e}", exc_info=True)
    
    def _get_target_node_keywords(self, running_services: List[str]) -> List[str]:
        """
        根据运行的服务确定需要清理的节点关键词
        
        Args:
            running_services: 运行中的服务列表，如 ['patrol', 'follow']
        
        Returns:
            List[str]: 节点关键词列表（已去重）
        """
        node_keywords = []
        
        # 巡逻模式使用的节点
        patrol_node_keywords = [
            'rslidar', 'rs_converter', 'fast_lio', 'yesense_pub',
            'utmtransformer', 'submap', 'can_control', 'yhs_can'
        ]
        
        # 跟随模式使用的节点
        follow_node_keywords = [
            'rslidar', 'rs_converter', 'fast_lio', 'yesense_pub',
            'rtabmap', 'nav2', 'bt_navigator', 'planner_server',
            'akm', 'can_control', 'yhs_can', 'uwb'
        ]
        
        if 'patrol' in running_services:
            node_keywords.extend(patrol_node_keywords)
        
        if 'follow' in running_services:
            node_keywords.extend(follow_node_keywords)
        
        # 去重并返回
        return list(set(node_keywords))
    
    def _check_process_permission(self, pid: int) -> Tuple[bool, str]:
        """
        检查是否有权限终止指定进程
        
        Args:
            pid: 进程ID
        
        Returns:
            (has_permission: bool, error_message: str)
        """
        try:
            process = psutil.Process(pid)
            current_uid = os.getuid()
            process_uid = process.uids().real
            
            # 检查是否是自己的进程或 root 用户
            if current_uid == 0 or current_uid == process_uid:
                return True, ""
            else:
                return False, f"权限不足：当前用户 UID={current_uid}，进程 UID={process_uid}"
        except psutil.NoSuchProcess:
            return False, f"进程 {pid} 不存在"
        except psutil.AccessDenied:
            return False, f"权限不足：无法访问进程 {pid}"
        except Exception as e:
            return False, f"检查权限失败: {str(e)}"
    
    def start_patrol(self, force: bool = False) -> Dict:
        """
        直接执行 all_bringup_car_submap.sh 脚本启动巡逻
        
        Args:
            force: 如果为True，即使已有脚本运行也强制重启
        
        Returns:
            Dict: 启动结果
        """
        self.logger.info(f"[巡逻启动] 开始执行 all_bringup_car_submap.sh，force={force}")
        
        # 检查脚本文件是否存在
        if not self.bringup_script_path.exists():
            error_msg = f"Script file not found: {self.bringup_script_path}"
            self.logger.error(error_msg)
            return {
                "status": "failed",
                "message": error_msg
            }
        
        # 检查是否已在运行
        if self.is_running and not force:
            if self.direct_process and self.direct_process.poll() is None:
                self.logger.warning(f"[巡逻启动] 巡逻已在运行中，PID: {self.direct_process.pid}")
                return {
                    "status": "already_running",
                    "message": "巡逻已在运行中",
                    "pid": self.direct_process.pid
                }
        
        # 如果强制重启，先停止所有脚本
        if force and self.is_running:
            self.logger.info("[巡逻启动] 强制重启，先停止所有脚本")
            self.stop_patrol()
            time.sleep(1)  # 等待进程完全停止
        
        try:
            # 准备环境变量
            env = os.environ.copy()
            
            # 确保 DISPLAY 设置（用于 gnome-terminal）
            if 'DISPLAY' not in env or not env['DISPLAY']:
                env['DISPLAY'] = ':0'
                self.logger.info(f"[环境变量] DISPLAY 未设置，使用默认值: {env['DISPLAY']}")
            
            # 确保 XAUTHORITY 设置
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
            
            # 直接执行 all_bringup_car_submap.sh
            # 使用 preexec_fn=os.setsid 创建新的进程组，便于后续终止整个进程树
            process = subprocess.Popen(
                ["bash", str(self.bringup_script_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(self.script_dir),
                env=env,
                preexec_fn=os.setsid  # 创建新的进程组
            )
            
            # 记录启动时间
            self.start_time = time.time()
            self.is_running = True
            self.direct_process = process
            
            self.logger.info(f"[巡逻启动] all_bringup_car_submap.sh 已启动，PID: {process.pid}")
            
            return {
                "status": "success",
                "message": "巡逻已启动",
                "pid": process.pid,
                "script": str(self.bringup_script_path)
            }
            
        except Exception as e:
            error_msg = f"Failed to start all_bringup_car_submap.sh: {str(e)}"
            self.logger.error(f"[巡逻启动] 启动失败: {e}", exc_info=True)
            self.is_running = False
            self.direct_process = None
            return {
                "status": "failed",
                "message": error_msg
            }
    
    def stop_patrol(self, force: bool = False) -> Dict:
        """
        停止巡逻功能
        停止 all_bringup_car_submap.sh 及其所有子进程（包括 gnome-terminal 启动的脚本和 ROS2 节点）
        
        Args:
            force: 是否强制停止（跳过优雅退出，直接 SIGKILL）
        
        Returns:
            Dict: 停止结果
        """
        if force:
            self.logger.info("[巡逻强制停止] 开始强制停止巡逻")
        else:
            self.logger.info("[巡逻停止] 开始停止巡逻")
        
        if not self.is_running:
            self.logger.info("[巡逻停止] 巡逻未在运行")
            return {
                "status": "success",
                "message": "巡逻未在运行",
                "count": 0
            }
        
        stopped_pids = []
        wait_timeout = 0.1 if force else 2.0  # 强制停止时缩短等待时间
        wait_after = 0.1 if force else 0.5  # 强制停止时缩短等待时间
        
        # 停止 all_bringup_car_submap.sh 进程及其所有子进程
        if self.direct_process:
            try:
                pid = self.direct_process.pid
                if force:
                    self.logger.info(f"[巡逻强制停止] 强制停止进程，PID: {pid}")
                else:
                    self.logger.info(f"[巡逻停止] 停止进程，PID: {pid}")
                
                # 使用进程树终止方法，确保所有子进程和孙进程都被终止
                if force:
                    # 强制停止：直接使用 SIGKILL
                    stopped_pids = self._kill_process_tree_force(pid)
                else:
                    # 正常停止：先 SIGTERM，再 SIGKILL
                    stopped_pids = self._kill_process_tree(pid)
                
                # 等待主进程结束
                try:
                    self.direct_process.wait(timeout=wait_timeout)
                except subprocess.TimeoutExpired:
                    if force:
                        self.logger.warning(f"[巡逻强制停止] 主进程未在 {wait_timeout} 秒内结束，强制终止")
                    else:
                        self.logger.warning(f"[巡逻停止] 主进程未在 {wait_timeout} 秒内结束，可能已被强制终止")
                
                # 额外检查：查找并终止可能遗留的 ROS2 节点进程
                # 这些进程可能是由脚本启动的，但父进程已经终止
                self._cleanup_orphaned_ros2_nodes()
                
                # 使用 ros2 node list 验证并清理遗留的 ROS2 节点
                self._cleanup_ros2_nodes_by_list()
                
                if force:
                    self.logger.info(f"[巡逻强制停止] 已停止 {len(stopped_pids)} 个进程")
                else:
                    self.logger.info(f"[巡逻停止] 已停止 {len(stopped_pids)} 个进程")
                
            except Exception as e:
                self.logger.error(f"[巡逻停止] 停止进程失败: {e}", exc_info=True)
            finally:
                self.direct_process = None
        
        # 等待进程完全停止
        time.sleep(wait_after)
        
        # 更新状态
        self.is_running = False
        self.start_time = None
        
        result = {
            "status": "success",
            "message": f"巡逻已{'强制' if force else ''}停止，共停止 {len(stopped_pids)} 个进程",
            "stopped_pids": stopped_pids,
            "count": len(stopped_pids),
            "force": force
        }
        
        if force:
            self.logger.info(f"[巡逻强制停止] 停止完成，共停止 {len(stopped_pids)} 个进程")
        else:
            self.logger.info(f"[巡逻停止] 停止完成，共停止 {len(stopped_pids)} 个进程")
        return result
    
    def _kill_process_tree_force(self, pid: int) -> List[int]:
        """
        强制终止进程树（直接使用 SIGKILL，不等待）
        
        Args:
            pid: 根进程ID
        
        Returns:
            List[int]: 已终止的进程PID列表
        """
        killed_pids = []
        try:
            # 获取所有子进程（在终止前获取，避免遗漏）
            all_child_pids = self._get_all_child_processes(pid)
            all_pids = [pid] + all_child_pids
            self.logger.info(f"[强制进程树终止] 需要强制终止的进程列表: {all_pids}")
            
            # 直接使用 SIGKILL 强制终止所有进程
            for target_pid in reversed(all_pids):  # 从最深层开始
                try:
                    process = psutil.Process(target_pid)
                    if process.is_running():
                        process.kill()  # 直接 SIGKILL
                        killed_pids.append(target_pid)
                        self.logger.debug(f"[强制进程树终止] 已强制终止进程 PID {target_pid}")
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
                except Exception as e:
                    self.logger.warning(f"[强制进程树终止] 终止进程 {target_pid} 失败: {e}")
            
            # 尝试使用进程组强制终止（如果进程组还存在）
            try:
                pgid = os.getpgid(pid)
                os.killpg(pgid, signal.SIGKILL)
                self.logger.debug(f"[强制进程树终止] 已向进程组 {pgid} 发送 SIGKILL")
            except (ProcessLookupError, OSError):
                pass
            
        except ProcessLookupError:
            self.logger.warning(f"[强制进程树终止] 进程 {pid} 不存在")
        except Exception as e:
            self.logger.error(f"[强制进程树终止] 强制终止进程树失败: {e}", exc_info=True)
        
        return killed_pids
    
    def get_patrol_status(self) -> Dict:
        """
        获取巡逻状态
        
        Returns:
            Dict: 巡逻状态信息
        """
        status = {
            "is_running": self.is_running,
            "start_time": self.start_time,
            "script": str(self.bringup_script_path)
        }
        
        # 添加进程信息
        if self.direct_process:
            status["process"] = {
                "pid": self.direct_process.pid,
                "is_alive": self.direct_process.poll() is None
            }
        
        return status


# ----------------------------
# 跟随脚本管理器
# ----------------------------

class FollowScriptManager(PatrolScriptManager):
    """管理跟随脚本的启动和停止（直接执行 all_bringup_car.sh）"""
    
    def __init__(self, script_dir: str = ".", bringup_script: str = "all_bringup_car.sh"):
        # 调用父类初始化，但使用不同的脚本
        self.script_dir = Path(script_dir)
        self.bringup_script_path = self.script_dir / bringup_script
        self.logger = logging.getLogger(__name__)
        
        # 跟随状态
        self.is_running = False
        self.start_time: Optional[float] = None
        self.direct_process: Optional[subprocess.Popen] = None  # 直接执行 all_bringup_car.sh 的进程
        
        self.logger.info(f"[跟随管理] 初始化完成，脚本路径: {self.bringup_script_path}")
    
    def start_follow(self, force: bool = False) -> Dict:
        """
        开始跟随（直接执行 all_bringup_car.sh）
        
        Args:
            force: 如果为True，即使已有脚本运行也强制重启
        
        Returns:
            Dict: 启动结果
        """
        self.logger.info(f"[跟随启动] 开始执行 all_bringup_car.sh，force={force}")
        
        # 检查脚本文件是否存在
        if not self.bringup_script_path.exists():
            error_msg = f"Script file not found: {self.bringup_script_path}"
            self.logger.error(error_msg)
            return {
                "status": "failed",
                "message": error_msg
            }
        
        # 检查是否已在运行
        if self.is_running and not force:
            if self.direct_process and self.direct_process.poll() is None:
                self.logger.warning(f"[跟随启动] 跟随已在运行中，PID: {self.direct_process.pid}")
                return {
                    "status": "already_running",
                    "message": "跟随已在运行中",
                    "pid": self.direct_process.pid
                }
        
        # 如果强制重启，先停止所有脚本
        if force and self.is_running:
            self.logger.info("[跟随启动] 强制重启，先停止所有脚本")
            self.stop_follow()
            time.sleep(1)  # 等待进程完全停止
        
        try:
            # 准备环境变量
            env = os.environ.copy()
            
            # 确保 DISPLAY 设置（用于 gnome-terminal）
            if 'DISPLAY' not in env or not env['DISPLAY']:
                env['DISPLAY'] = ':0'
                self.logger.info(f"[环境变量] DISPLAY 未设置，使用默认值: {env['DISPLAY']}")
            
            # 确保 XAUTHORITY 设置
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
            
            # 直接执行 all_bringup_car.sh
            # 使用 preexec_fn=os.setsid 创建新的进程组，便于后续终止整个进程树
            process = subprocess.Popen(
                ["bash", str(self.bringup_script_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(self.script_dir),
                env=env,
                preexec_fn=os.setsid  # 创建新的进程组
            )
            
            # 记录启动时间
            self.start_time = time.time()
            self.is_running = True
            self.direct_process = process
            
            self.logger.info(f"[跟随启动] all_bringup_car.sh 已启动，PID: {process.pid}")
            
            return {
                "status": "success",
                "message": "跟随已启动",
                "pid": process.pid,
                "script": str(self.bringup_script_path)
            }
            
        except Exception as e:
            error_msg = f"Failed to start all_bringup_car.sh: {str(e)}"
            self.logger.error(f"[跟随启动] 启动失败: {e}", exc_info=True)
            self.is_running = False
            self.direct_process = None
            return {
                "status": "failed",
                "message": error_msg
            }
    
    def stop_follow(self, force: bool = False) -> Dict:
        """
        停止跟随
        
        Args:
            force: 是否强制停止（跳过优雅退出，直接 SIGKILL）
        
        Returns:
            Dict: 停止结果
        """
        if force:
            self.logger.info("[跟随强制停止] 开始强制停止跟随")
        else:
            self.logger.info("[跟随停止] 开始停止跟随")
        
        if not self.is_running:
            self.logger.info("[跟随停止] 跟随未在运行")
            return {
                "status": "success",
                "message": "跟随未在运行",
                "count": 0
            }
        
        stopped_pids = []
        wait_timeout = 0.1 if force else 2.0  # 强制停止时缩短等待时间
        wait_after = 0.1 if force else 0.5  # 强制停止时缩短等待时间
        
        # 停止 all_bringup_car.sh 进程及其所有子进程
        if self.direct_process:
            try:
                pid = self.direct_process.pid
                if force:
                    self.logger.info(f"[跟随强制停止] 强制停止进程，PID: {pid}")
                else:
                    self.logger.info(f"[跟随停止] 停止进程，PID: {pid}")
                
                # 使用进程树终止方法，确保所有子进程和孙进程都被终止
                if force:
                    # 强制停止：直接使用 SIGKILL
                    stopped_pids = self._kill_process_tree_force(pid)
                else:
                    # 正常停止：先 SIGTERM，再 SIGKILL
                    stopped_pids = self._kill_process_tree(pid)
                
                # 等待主进程结束
                try:
                    self.direct_process.wait(timeout=wait_timeout)
                except subprocess.TimeoutExpired:
                    if force:
                        self.logger.warning(f"[跟随强制停止] 主进程未在 {wait_timeout} 秒内结束，强制终止")
                    else:
                        self.logger.warning(f"[跟随停止] 主进程未在 {wait_timeout} 秒内结束，可能已被强制终止")
                
                # 额外检查：查找并终止可能遗留的 ROS2 节点进程
                # 这些进程可能是由脚本启动的，但父进程已经终止
                self._cleanup_orphaned_ros2_nodes()
                
                # 使用 ros2 node list 验证并清理遗留的 ROS2 节点
                self._cleanup_ros2_nodes_by_list()
                
                if force:
                    self.logger.info(f"[跟随强制停止] 已停止 {len(stopped_pids)} 个进程")
                else:
                    self.logger.info(f"[跟随停止] 已停止 {len(stopped_pids)} 个进程")
                
            except Exception as e:
                self.logger.error(f"[跟随停止] 停止进程失败: {e}", exc_info=True)
            finally:
                self.direct_process = None
        
        # 等待进程完全停止
        time.sleep(wait_after)
        
        # 更新状态
        self.is_running = False
        self.start_time = None
        
        result = {
            "status": "success",
            "message": f"跟随已{'强制' if force else ''}停止，共停止 {len(stopped_pids)} 个进程",
            "stopped_pids": stopped_pids,
            "count": len(stopped_pids),
            "force": force
        }
        
        if force:
            self.logger.info(f"[跟随强制停止] 停止完成，共停止 {len(stopped_pids)} 个进程")
        else:
            self.logger.info(f"[跟随停止] 停止完成，共停止 {len(stopped_pids)} 个进程")
        return result
    
    def get_follow_status(self) -> Dict:
        """
        获取跟随状态
        
        Returns:
            Dict: 跟随状态信息
        """
        # 复用父类的 get_patrol_status 逻辑
        return self.get_patrol_status()
    
    def _cleanup_orphaned_ros2_nodes(self):
        """
        清理可能遗留的 ROS2 节点进程（跟随模式）
        """
        try:
            # 跟随模式使用的脚本名称
            script_names = ['rslidar', 'rs_convert', 'imu', 'fastlio', 'rtabmap', 'akm_car', 'frmax', 'uwbfollow']
            
            ros2_keywords = [
                'ros2', 'ros', 'fast_lio', 'rslidar', 'rtabmap', 
                'akm_car', 'frmax', 'uwbfollow', 'imu', 'rs_convert',
                'fastlio', 'rtabmap', 'akm', 'frmax', 'uwb'
            ]
            
            orphaned_pids = []
            for proc in psutil.process_iter(['pid', 'name', 'cmdline', 'ppid']):
                try:
                    proc_info = proc.info
                    cmdline = ' '.join(proc_info.get('cmdline', []) or [])
                    name = proc_info.get('name', '').lower()
                    pid = proc_info['pid']
                    
                    # 跳过系统进程
                    if pid == 1 or pid < 100:
                        continue
                    
                    # 检查是否包含 ROS2 关键词或脚本名称
                    is_ros2_process = False
                    matched_keyword = None
                    for keyword in ros2_keywords + script_names:
                        if keyword.lower() in name or keyword.lower() in cmdline.lower():
                            is_ros2_process = True
                            matched_keyword = keyword
                            break
                    
                    if is_ros2_process:
                        # 检查父进程链，看是否与 all_bringup_car.sh 相关
                        is_related = False
                        current_pid = pid
                        max_depth = 10
                        depth = 0
                        
                        while current_pid and depth < max_depth:
                            try:
                                current_proc = psutil.Process(current_pid)
                                current_cmdline = ' '.join(current_proc.cmdline() or [])
                                
                                # 如果父进程是 all_bringup_car.sh 或 gnome-terminal，说明是相关的
                                if 'all_bringup_car.sh' in current_cmdline or 'gnome-terminal' in current_cmdline:
                                    is_related = True
                                    break
                                
                                ppid = current_proc.ppid()
                                if ppid == 1:
                                    break
                                current_pid = ppid
                                depth += 1
                            except (psutil.NoSuchProcess, psutil.AccessDenied):
                                break
                        
                        if not is_related:
                            try:
                                proc_obj = psutil.Process(pid)
                                ppid = proc_obj.ppid()
                                if ppid == 1 or ppid < 100:
                                    orphaned_pids.append(pid)
                                    self.logger.info(f"[清理孤儿进程-跟随] 发现孤儿进程: PID {pid}, 命令: {cmdline[:100]}, 匹配关键词: {matched_keyword}")
                            except (psutil.NoSuchProcess, psutil.AccessDenied):
                                pass
                
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
                except Exception as e:
                    self.logger.debug(f"[清理孤儿进程-跟随] 检查进程失败: {e}")
                    continue
            
            # 终止发现的孤儿进程
            if orphaned_pids:
                self.logger.info(f"[清理孤儿进程-跟随] 发现 {len(orphaned_pids)} 个可能的孤儿进程，尝试终止")
                for orphan_pid in orphaned_pids:
                    try:
                        orphan_process = psutil.Process(orphan_pid)
                        if orphan_process.is_running():
                            has_permission, _ = self._check_process_permission(orphan_pid)
                            if has_permission:
                                orphan_process.terminate()
                                self.logger.info(f"[清理孤儿进程-跟随] 已终止孤儿进程 PID {orphan_pid}")
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                    except Exception as e:
                        self.logger.warning(f"[清理孤儿进程-跟随] 终止孤儿进程 {orphan_pid} 失败: {e}")
                
                time.sleep(0.3)
                
                for orphan_pid in orphaned_pids:
                    try:
                        orphan_process = psutil.Process(orphan_pid)
                        if orphan_process.is_running():
                            orphan_process.kill()
                            self.logger.info(f"[清理孤儿进程-跟随] 强制终止孤儿进程 PID {orphan_pid}")
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
        except Exception as e:
            self.logger.error(f"[清理孤儿进程-跟随] 清理孤儿进程失败: {e}", exc_info=True)


# ----------------------------
# 全局实例
# ----------------------------

# 创建巡逻管理器实例
patrol_manager = PatrolScriptManager(script_dir=".")

# 创建跟随管理器实例
follow_manager = FollowScriptManager(script_dir=".")

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)
patrol_manager.logger = logger
follow_manager.logger = logger


# ----------------------------
# 强制清理 ROS2 节点函数
# ----------------------------

def force_cleanup_ros2_nodes_by_services(running_services: List[str]) -> Dict:
    """
    根据运行的服务强制清理相关的 ROS2 节点
    
    Args:
        running_services: 运行中的服务列表，如 ['patrol', 'follow']
    
    Returns:
        Dict: 清理结果，包含清理的节点和进程信息
    """
    logger.info(f"[强制清理ROS2节点] 开始清理服务相关的节点，服务: {running_services}")
    
    if not running_services:
        logger.info("[强制清理ROS2节点] 没有运行中的服务，跳过清理")
        return {
            "cleaned_nodes": [],
            "cleaned_pids": [],
            "count": 0
        }
    
    # 使用 patrol_manager 的方法获取节点关键词
    node_keywords = patrol_manager._get_target_node_keywords(running_services)
    logger.info(f"[强制清理ROS2节点] 目标节点关键词: {node_keywords}")
    
    # 获取当前运行的 ROS2 节点列表
    running_nodes = patrol_manager._get_ros2_nodes()
    
    if not running_nodes:
        logger.debug("[强制清理ROS2节点] 没有运行中的 ROS2 节点")
        return {
            "cleaned_nodes": [],
            "cleaned_pids": [],
            "count": 0
        }
    
    # 查找需要清理的节点
    nodes_to_cleanup = []
    for node in running_nodes:
        node_lower = node.lower()
        for keyword in node_keywords:
            if keyword.lower() in node_lower:
                nodes_to_cleanup.append(node)
                logger.info(f"[强制清理ROS2节点] 发现需要清理的节点: {node}")
                break
    
    if not nodes_to_cleanup:
        logger.debug("[强制清理ROS2节点] 没有需要清理的节点")
        return {
            "cleaned_nodes": [],
            "cleaned_pids": [],
            "count": 0
        }
    
    # 根据节点名称查找对应的进程
    node_pids = patrol_manager._find_processes_by_ros2_nodes(nodes_to_cleanup)
    
    cleaned_pids = []
    if node_pids:
        logger.info(f"[强制清理ROS2节点] 找到 {len(node_pids)} 个与节点相关的进程，开始强制终止")
        
        # 强制终止这些进程（直接 SIGKILL，不等待）
        for node_pid in node_pids:
            try:
                has_permission, _ = patrol_manager._check_process_permission(node_pid)
                if not has_permission:
                    logger.warning(f"[强制清理ROS2节点] 权限不足，无法终止进程 {node_pid}")
                    continue
                
                node_process = psutil.Process(node_pid)
                if node_process.is_running():
                    # 直接 SIGKILL，不等待
                    try:
                        node_process.kill()
                        cleaned_pids.append(node_pid)
                        logger.info(f"[强制清理ROS2节点] 已强制终止进程 {node_pid}")
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            except Exception as e:
                logger.warning(f"[强制清理ROS2节点] 终止进程 {node_pid} 失败: {e}")
        
        # 短暂等待后再次检查
        time.sleep(0.1)
        
        # 再次检查节点是否已停止
        remaining_nodes = patrol_manager._get_ros2_nodes()
        remaining_target_nodes = [n for n in remaining_nodes for kw in node_keywords if kw.lower() in n.lower()]
        
        if remaining_target_nodes:
            logger.warning(f"[强制清理ROS2节点] 仍有 {len(remaining_target_nodes)} 个节点在运行: {remaining_target_nodes}")
            # 再次尝试清理
            for node in remaining_target_nodes:
                remaining_pids = patrol_manager._find_processes_by_ros2_nodes([node])
                for pid in remaining_pids:
                    try:
                        psutil.Process(pid).kill()
                        if pid not in cleaned_pids:
                            cleaned_pids.append(pid)
                        logger.info(f"[强制清理ROS2节点] 二次清理：已强制终止进程 {pid}")
                    except:
                        pass
        else:
            logger.info("[强制清理ROS2节点] 所有相关 ROS2 节点已成功终止")
    else:
        logger.warning(f"[强制清理ROS2节点] 未找到节点对应的进程: {nodes_to_cleanup}")
    
    result = {
        "cleaned_nodes": nodes_to_cleanup,
        "cleaned_pids": cleaned_pids,
        "count": len(cleaned_pids)
    }
    
    logger.info(f"[强制清理ROS2节点] 清理完成，共清理 {len(cleaned_pids)} 个进程")
    return result


# ----------------------------
# API 请求模型
# ----------------------------

class StartPatrolRequest(BaseModel):
    """开始巡逻请求"""
    force: bool = False  # 是否强制重启

class StartFollowRequest(BaseModel):
    """开始跟随请求"""
    force: bool = False  # 是否强制重启


# ----------------------------
# API 接口
# ----------------------------

@app.get("/state_control/health")
def health_check():
    """健康检查"""
    return {
        "status": "ok",
        "service": "status-control-server",
        "port": 8082
    }


@app.post("/state_control/start_patrol")
def start_patrol(request: StartPatrolRequest = StartPatrolRequest()):
    """
    开始巡逻（直接执行 all_bringup_car_submap.sh）
    
    请求体:
    {
        "force": false  // 可选，是否强制重启
    }
    
    说明：
    - 直接执行 all_bringup_car_submap.sh 脚本
    - 脚本会在 gnome-terminal 中启动（需要图形界面）
    """
    logger.info(f"[API] 接收开始巡逻请求，force={request.force}")
    
    try:
        result = patrol_manager.start_patrol(force=request.force)
        logger.info(f"[API] 开始巡逻完成，状态: {result.get('status')}")
        return result
    except Exception as e:
        logger.error(f"[API] 开始巡逻失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to start patrol: {str(e)}")


@app.post("/state_control/stop_patrol")
def stop_patrol():
    """
    停止巡逻
    """
    logger.info("[API] 接收停止巡逻请求")
    
    try:
        result = patrol_manager.stop_patrol()
        logger.info(f"[API] 停止巡逻完成，状态: {result.get('status')}")
        return result
    except Exception as e:
        logger.error(f"[API] 停止巡逻失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to stop patrol: {str(e)}")


@app.get("/state_control/patrol_status")
def get_patrol_status():
    """
    获取巡逻状态
    """
    try:
        status = patrol_manager.get_patrol_status()
        return status
    except Exception as e:
        logger.error(f"[API] 获取巡逻状态失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get patrol status: {str(e)}")


@app.post("/state_control/start_follow")
def start_follow(request: StartFollowRequest = StartFollowRequest()):
    """
    开始跟随（直接执行 all_bringup_car.sh）
    
    请求体:
    {
        "force": false  // 可选，是否强制重启
    }
    
    说明：
    - 直接执行 all_bringup_car.sh 脚本
    - 脚本会在 gnome-terminal 中启动（需要图形界面）
    """
    logger.info(f"[API] 接收开始跟随请求，force={request.force}")
    
    try:
        result = follow_manager.start_follow(force=request.force)
        logger.info(f"[API] 开始跟随完成，状态: {result.get('status')}")
        return result
    except Exception as e:
        logger.error(f"[API] 开始跟随失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to start follow: {str(e)}")


@app.post("/state_control/stop_follow")
def stop_follow():
    """
    停止跟随
    """
    logger.info("[API] 接收停止跟随请求")
    
    try:
        result = follow_manager.stop_follow()
        logger.info(f"[API] 停止跟随完成，状态: {result.get('status')}")
        return result
    except Exception as e:
        logger.error(f"[API] 停止跟随失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to stop follow: {str(e)}")


@app.get("/state_control/follow_status")
def get_follow_status():
    """
    获取跟随状态
    """
    try:
        status = follow_manager.get_follow_status()
        return status
    except Exception as e:
        logger.error(f"[API] 获取跟随状态失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get follow status: {str(e)}")


@app.post("/state_control/force_stop_all")
def force_stop_all():
    """
    强制停止所有运行中的服务（巡逻/跟随）
    只清理当前运行服务相关的 ROS2 节点
    
    说明：
    - 强制停止所有正在运行的服务（巡逻和/或跟随）
    - 跳过优雅退出，直接使用 SIGKILL 终止进程
    - 只清理当前运行服务相关的 ROS2 节点，不影响其他节点
    - 适用于紧急情况或系统无响应时的快速停止
    """
    logger.info("[API] 接收强制停止所有服务请求")
    
    try:
        # 1. 检查哪些服务正在运行
        running_services = []
        if patrol_manager.is_running:
            running_services.append('patrol')
            logger.info("[API] 检测到巡逻服务正在运行")
        if follow_manager.is_running:
            running_services.append('follow')
            logger.info("[API] 检测到跟随服务正在运行")
        
        # 2. 如果没有运行的服务，直接返回
        if not running_services:
            logger.info("[API] 没有运行中的服务")
            return {
                "status": "success",
                "message": "没有运行中的服务",
                "stopped_services": [],
                "stopped_results": {},
                "cleaned_nodes": {},
                "count": 0
            }
        
        logger.info(f"[API] 开始强制停止服务: {running_services}")
        
        # 3. 强制停止所有运行的服务
        stopped_results = {}
        all_stopped_pids = []
        
        if 'patrol' in running_services:
            logger.info("[API] 强制停止巡逻服务")
            result = patrol_manager.stop_patrol(force=True)
            stopped_results['patrol'] = result
            all_stopped_pids.extend(result.get('stopped_pids', []))
        
        if 'follow' in running_services:
            logger.info("[API] 强制停止跟随服务")
            result = follow_manager.stop_follow(force=True)
            stopped_results['follow'] = result
            all_stopped_pids.extend(result.get('stopped_pids', []))
        
        # 4. 根据运行的服务，强制清理相关的 ROS2 节点
        # 只清理当前运行服务相关的节点
        cleaned_nodes_result = force_cleanup_ros2_nodes_by_services(running_services)
        
        # 5. 汇总结果
        total_count = len(all_stopped_pids) + cleaned_nodes_result.get('count', 0)
        
        result = {
            "status": "success",
            "message": f"强制停止完成，共停止 {total_count} 个进程",
            "stopped_services": running_services,
            "stopped_results": stopped_results,
            "cleaned_nodes": {
                "nodes": cleaned_nodes_result.get('cleaned_nodes', []),
                "pids": cleaned_nodes_result.get('cleaned_pids', []),
                "count": cleaned_nodes_result.get('count', 0)
            },
            "total_stopped_pids": all_stopped_pids,
            "count": total_count
        }
        
        logger.info(f"[API] 强制停止完成，共停止 {total_count} 个进程")
        return result
        
    except Exception as e:
        logger.error(f"[API] 强制停止失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to force stop all services: {str(e)}")


# ----------------------------
# 服务启动
# ----------------------------

if __name__ == "__main__":
    import uvicorn
    
    # 日志：服务启动信息
    print("=" * 60)
    print(f"Status Control Server Starting...")
    print(f"启动时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Python版本: {sys.version.split()[0]}")
    print(f"工作目录: {os.getcwd()}")
    print(f"服务地址: http://0.0.0.0:8082")
    print(f"API基础路径: http://evaluation.rceid.com/state_control/")
    print("=" * 60)
    
    logger.info("[服务启动] Status Control Server 正在启动...")
    logger.info(f"[服务启动] 工作目录: {os.getcwd()}")
    logger.info(f"[服务启动] 脚本目录: {patrol_manager.script_dir}")
    logger.info(f"[服务启动] 巡逻启动脚本: {patrol_manager.bringup_script_path}")
    logger.info(f"[服务启动] 说明: 巡逻功能使用 all_bringup_car_submap.sh，跟随功能使用 all_bringup_car.sh")
    
    try:
        from systemd._daemon import notify
        notify("READY=1")
        logger.info("[服务启动] systemd 通知已发送")
    except Exception:
        logger.debug("[服务启动] systemd 通知失败（可能不在 systemd 环境中）")
    
    logger.info("[服务启动] 启动 Uvicorn 服务器...")
    uvicorn.run(app, host="0.0.0.0", port=8082)


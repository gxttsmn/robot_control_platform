#!/usr/bin/env python3
"""
ROS2 HTTP Bridge Server
接收 HTTP POST 请求，发布到 ROS2 topic

使用方法:
    python3 ros2_http.py

依赖安装:
    pip3 install flask
    或
    pip3 install fastapi uvicorn

API 端点:
    GET  /health          - 健康检查
    POST /api/gps_goal   - 发布 GPS 目标点
    POST /api/cancel_nav - 取消导航（可选）
"""

"""
说明：
本脚本最初用于“HTTP → ROS2 topic”的桥接，因此默认依赖 rclpy。
但在系统部署中，经常存在 ROS2 环境未 source、或 rclpy 不可用的情况。

为保证“作为一个独立 HTTP API 服务”也能稳定随系统启动，本文件改为：
- ROS2 相关依赖可选：rclpy 不可用时，HTTP 服务仍会启动
- /api/gps_goal 等端点在 ROS2 不可用时会返回明确错误信息
"""

ROS2_AVAILABLE = False
ROS2_IMPORT_ERROR = ""

try:
    import rclpy
    from rclpy.node import Node
    from sensor_msgs.msg import NavSatFix
    from std_msgs.msg import Header
    ROS2_AVAILABLE = True
except Exception as e:
    # 不让 import 失败阻塞 HTTP 服务启动
    ROS2_AVAILABLE = False
    ROS2_IMPORT_ERROR = str(e)
    rclpy = None  # type: ignore
    Node = object  # type: ignore
    NavSatFix = object  # type: ignore
    Header = object  # type: ignore
import json
import sys

# HTTP 服务器库（选择一种）
USE_FLASK = False
USE_FASTAPI = False

try:
    from flask import Flask, request, jsonify
    USE_FLASK = True
    print("使用 Flask 框架")
except ImportError:
    try:
        from fastapi import FastAPI, Request
        from fastapi.responses import JSONResponse
        USE_FASTAPI = True
        print("使用 FastAPI 框架")
    except ImportError:
        print("错误: 请安装 Flask 或 FastAPI")
        print("安装 Flask: pip3 install flask")
        print("安装 FastAPI: pip3 install fastapi uvicorn")
        sys.exit(1)


if ROS2_AVAILABLE:
    class ROS2HTTPBridge(Node):
        """ROS2 节点：发布 GPS 目标点到 topic"""
        
        def __init__(self):
            super().__init__('ros2_http_bridge')
            
            # 创建发布者
            self.gps_goal_publisher = self.create_publisher(
                NavSatFix,
                '/web_gps_goal',
                10
            )
            
            self.get_logger().info('ROS2 HTTP Bridge 节点已启动')
            self.get_logger().info('监听话题: /web_gps_goal')

        def publish_gps_goal(self, latitude, longitude, altitude=0.0):
            """
            发布 GPS 目标点到 ROS2 topic
            
            Args:
                latitude: 纬度 (-90 到 90)
                longitude: 经度 (-180 到 180)
                altitude: 海拔高度（米，默认 0.0）
            
            Returns:
                bool: 发布成功返回 True
            """
            try:
                msg = NavSatFix()
                
                # 设置 header
                msg.header = Header()
                msg.header.stamp = self.get_clock().now().to_msg()
                msg.header.frame_id = 'earth'
                
                # 设置 GPS 坐标
                msg.latitude = float(latitude)
                msg.longitude = float(longitude)
                msg.altitude = float(altitude)
                
                # 设置状态
                msg.status.status = 0  # STATUS_FIX
                msg.status.service = 1  # SERVICE_GPS
                
                # 发布消息
                self.gps_goal_publisher.publish(msg)
                
                self.get_logger().info(
                    f'发布 GPS 目标: lat={latitude:.6f}, lon={longitude:.6f}, alt={altitude:.2f}'
                )
                
                return True
            except Exception as e:
                self.get_logger().error(f'发布 GPS 目标失败: {str(e)}')
                return False
else:
    class ROS2HTTPBridge:
        """无 ROS2 环境时的占位实现（保证 HTTP 服务可启动）"""

        def publish_gps_goal(self, latitude, longitude, altitude=0.0):
            return False


# 全局 ROS2 节点
ros2_node = None

# Flask 版本
if USE_FLASK:
    app = Flask(__name__)
    
    @app.route('/health', methods=['GET'])
    def health():
        """健康检查端点"""
        return jsonify({
            'status': 'ok',
            'service': 'ros2_http_bridge',
            'ros2_connected': ros2_node is not None and ROS2_AVAILABLE,
            'framework': 'Flask'
        })
    
    @app.route('/api/gps_goal', methods=['POST'])
    def gps_goal():
        """接收 GPS 目标点并发布到 ROS2"""
        try:
            data = request.get_json()
            
            if not data:
                return jsonify({
                    'success': False,
                    'error': '请求体为空'
                }), 400
            
            # 验证必需字段
            if 'latitude' not in data or 'longitude' not in data:
                return jsonify({
                    'success': False,
                    'error': '缺少必需字段: latitude, longitude'
                }), 400
            
            lat = data['latitude']
            lon = data['longitude']
            alt = data.get('altitude', 0.0)
            
            # 验证坐标范围
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                return jsonify({
                    'success': False,
                    'error': '坐标值超出有效范围: lat应在[-90,90], lon应在[-180,180]'
                }), 400
            
            # 发布到 ROS2
            if ros2_node and ROS2_AVAILABLE:
                success = ros2_node.publish_gps_goal(lat, lon, alt)
                if success:
                    return jsonify({
                        'success': True,
                        'message': 'GPS 目标已发布到 ROS2 topic',
                        'data': {
                            'latitude': lat,
                            'longitude': lon,
                            'altitude': alt,
                            'topic': '/web_gps_goal'
                        }
                    })
                else:
                    return jsonify({
                        'success': False,
                        'error': 'ROS2 发布失败'
                    }), 500
            else:
                return jsonify({
                    'success': False,
                    'error': 'ROS2 不可用或节点未初始化'
                }), 500
                
        except Exception as e:
            return jsonify({
                'success': False,
                'error': f'服务器错误: {str(e)}'
            }), 500
    
    @app.route('/api/cancel_nav', methods=['POST'])
    def cancel_nav():
        """取消导航（可选功能）"""
        # TODO: 实现取消导航逻辑
        # 可以发布到 /navigate_to_pose/_action/cancel_goal 话题
        return jsonify({
            'success': True,
            'message': '取消导航请求已接收（功能待实现）'
        })
    
    @app.route('/api/info', methods=['GET'])
    def info():
        """获取服务器信息"""
        return jsonify({
            'service': 'ros2_http_bridge',
            'framework': 'Flask',
            'ros2_connected': ros2_node is not None and ROS2_AVAILABLE,
            'ros2_available': ROS2_AVAILABLE,
            'ros2_import_error': ROS2_IMPORT_ERROR,
            'endpoints': {
                'health': 'GET /health',
                'gps_goal': 'POST /api/gps_goal',
                'cancel_nav': 'POST /api/cancel_nav',
                'info': 'GET /api/info'
            }
        })


# FastAPI 版本
if USE_FASTAPI:
    app = FastAPI(title="ROS2 HTTP Bridge", version="1.0.0")
    
    @app.get('/health')
    async def health():
        """健康检查端点"""
        return {
            'status': 'ok',
            'service': 'ros2_http_bridge',
            'ros2_connected': ros2_node is not None and ROS2_AVAILABLE,
            'framework': 'FastAPI'
        }
    
    @app.post('/api/gps_goal')
    async def gps_goal(request: Request):
        """接收 GPS 目标点并发布到 ROS2"""
        try:
            data = await request.json()
            
            if not data:
                return JSONResponse(
                    status_code=400,
                    content={
                        'success': False,
                        'error': '请求体为空'
                    }
                )
            
            # 验证必需字段
            if 'latitude' not in data or 'longitude' not in data:
                return JSONResponse(
                    status_code=400,
                    content={
                        'success': False,
                        'error': '缺少必需字段: latitude, longitude'
                    }
                )
            
            lat = data['latitude']
            lon = data['longitude']
            alt = data.get('altitude', 0.0)
            
            # 验证坐标范围
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                return JSONResponse(
                    status_code=400,
                    content={
                        'success': False,
                        'error': '坐标值超出有效范围: lat应在[-90,90], lon应在[-180,180]'
                    }
                )
            
            # 发布到 ROS2
            if ros2_node and ROS2_AVAILABLE:
                success = ros2_node.publish_gps_goal(lat, lon, alt)
                if success:
                    return {
                        'success': True,
                        'message': 'GPS 目标已发布到 ROS2 topic',
                        'data': {
                            'latitude': lat,
                            'longitude': lon,
                            'altitude': alt,
                            'topic': '/web_gps_goal'
                        }
                    }
                else:
                    return JSONResponse(
                        status_code=500,
                        content={
                            'success': False,
                            'error': 'ROS2 发布失败'
                        }
                    )
            else:
                return JSONResponse(
                    status_code=500,
                    content={
                        'success': False,
                        'error': 'ROS2 不可用或节点未初始化'
                    }
                )
                
        except Exception as e:
            return JSONResponse(
                status_code=500,
                content={
                    'success': False,
                    'error': f'服务器错误: {str(e)}'
                }
            )
    
    @app.post('/api/cancel_nav')
    async def cancel_nav():
        """取消导航（可选功能）"""
        return {
            'success': True,
            'message': '取消导航请求已接收（功能待实现）'
        }
    
    @app.get('/api/info')
    async def info():
        """获取服务器信息"""
        return {
            'service': 'ros2_http_bridge',
            'framework': 'FastAPI',
            'ros2_connected': ros2_node is not None and ROS2_AVAILABLE,
            'ros2_available': ROS2_AVAILABLE,
            'ros2_import_error': ROS2_IMPORT_ERROR,
            'endpoints': {
                'health': 'GET /health',
                'gps_goal': 'POST /api/gps_goal',
                'cancel_nav': 'POST /api/cancel_nav',
                'info': 'GET /api/info'
            }
        }


def main():
    """主函数"""
    global ros2_node
    
    print("=" * 60)
    print("ROS2 HTTP Bridge Server")
    print("=" * 60)
    
    # 初始化 ROS2（可选）
    if ROS2_AVAILABLE:
        try:
            rclpy.init()
            ros2_node = ROS2HTTPBridge()
            print("✅ ROS2 节点已启动")
            print(f"   话题: /web_gps_goal")
        except Exception as e:
            # 不让 ROS2 初始化失败阻塞 HTTP 服务启动
            print(f"⚠ ROS2 初始化失败，将以纯 HTTP 模式运行: {str(e)}")
            ros2_node = None
    else:
        print("⚠ 未检测到 ROS2(rclpy) 环境，将以纯 HTTP 模式运行")
        if ROS2_IMPORT_ERROR:
            print(f"   rclpy import error: {ROS2_IMPORT_ERROR}")
    
    print(f"✅ 使用框架: {'Flask' if USE_FLASK else 'FastAPI'}")
    print("✅ HTTP 服务器准备就绪")
    print("=" * 60)
    print("API 端点:")
    print("  GET  /health          - 健康检查")
    print("  POST /api/gps_goal    - 发布 GPS 目标点")
    print("  POST /api/cancel_nav  - 取消导航")
    print("  GET  /api/info        - 服务器信息")
    print("=" * 60)
    print("监听地址: 0.0.0.0:8081")
    print("等待 HTTP 请求...")
    print("=" * 60)
    
    # 启动 HTTP 服务器
    try:
        if USE_FLASK:
            # Flask 开发服务器
            # 生产环境建议使用 gunicorn: gunicorn -w 4 -b 0.0.0.0:8081 ros2_http:app
            app.run(host='0.0.0.0', port=8081, debug=False, threaded=True)
        else:
            # FastAPI 使用 uvicorn
            import uvicorn
            uvicorn.run(app, host='0.0.0.0', port=8081, log_level='info')
    except KeyboardInterrupt:
        print("\n收到中断信号，正在关闭...")
    except Exception as e:
        print(f"❌ HTTP 服务器错误: {str(e)}")
    finally:
        # 清理 ROS2 资源
        if ROS2_AVAILABLE:
            try:
                if ros2_node and hasattr(ros2_node, "destroy_node"):
                    ros2_node.destroy_node()
                if rclpy is not None:
                    rclpy.shutdown()
            except Exception:
                pass
        print("✅ 服务器已关闭")


if __name__ == '__main__':
    main()


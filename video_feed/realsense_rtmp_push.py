#!/usr/bin/env python3
import cv2
import numpy as np
import pyrealsense2 as rs
import subprocess as sp
import time
import threading
import queue
import sys
from collections import deque
from flask import Flask, Response, jsonify, render_template_string

# ================== 配置 ==================
# 生产环境 RTMP 推流地址（华为云）
RTMP_URL = "rtmp://10.8.0.1:1936/live/realsense"
# 调试模式本地 HTTP 预览服务监听地址
DEBUG_HTTP_HOST = "0.0.0.0"
DEBUG_HTTP_PORT = 8184
# 采集分辨率与帧率
WIDTH, HEIGHT, FPS = 640, 480, 15
# 采集到推流的队列上限，超出则丢帧以控制内存与延迟
QUEUE_MAX_SIZE = 3
# 运行模式：prod 推华为云；debug 本地 HTTP 预览。通过修改此变量切换
DEFAULT_MODE = "prod"
# =========================================

def create_ffmpeg_process():
    command = [
        'ffmpeg',
        '-y',
        '-f', 'rawvideo',
        '-vcodec', 'rawvideo',
        '-pix_fmt', 'bgr24',
        '-s', f'{WIDTH}x{HEIGHT}',
        '-r', str(FPS),
        '-i', '-',
        '-c:v', 'libx264',
        '-pix_fmt', 'yuv420p',
        '-preset', 'ultrafast',
        '-tune', 'zerolatency',
        '-b:v', '1000k',
        '-force_key_frames', 'expr:gte(t,0)',
        '-sc_threshold', '0',
        '-f', 'flv',
        RTMP_URL
    ]
    proc = sp.Popen(
        command,
        stdin=sp.PIPE,
        stderr=sp.PIPE,
        stdout=sp.DEVNULL
    )
    print("🎬 FFmpeg command:", " ".join(command))
    # 启动线程读取 stderr，防止缓冲区满导致 FFmpeg 卡死
    def log_stderr():
        try:
            for line in iter(proc.stderr.readline, b''):
                # 说明：FFmpeg stderr 会非常高频，直接打印会导致控制台刷新过快。
                # 这里只保留明显的错误信息，便于定位故障同时避免刷屏。
                text = line.decode('utf-8', errors='replace').strip()
                lower = text.lower()
                if "error" in lower or "failed" in lower:
                    print(f"[FFmpeg] {text}", file=sys.stderr)
        except Exception as e:
            print(f"[FFmpeg stderr reader error] {e}", file=sys.stderr)

    threading.Thread(target=log_stderr, daemon=True, name="FFmpeg-Logger").start()
    return proc

def writer_thread(ffmpeg_proc, frame_queue):
    """从队列安全写入帧到 FFmpeg，避免采集线程阻塞"""
    while True:
        try:
            frame_bytes = frame_queue.get(timeout=5)
            if frame_bytes is None:  # 退出信号
                break

            # 检查 FFmpeg 是否已退出
            if ffmpeg_proc.poll() is not None:
                print("❌ FFmpeg process has exited", file=sys.stderr)
                break

            try:
                ffmpeg_proc.stdin.write(frame_bytes)
                ffmpeg_proc.stdin.flush()
            except (BrokenPipeError, OSError) as e:
                print(f"❌ Failed to write to FFmpeg stdin: {e}", file=sys.stderr)
                break

        except queue.Empty:
            # 超时，检查 FFmpeg 是否还活着
            if ffmpeg_proc.poll() is not None:
                print("❌ FFmpeg died during idle wait", file=sys.stderr)
                break

    try:
        ffmpeg_proc.stdin.close()
    except:
        pass
# =============== Debug HTTP preview ===============
DEBUG_HTML = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>RealSense Debug Preview</title>
  <style>
    body { margin: 0; font-family: Arial, sans-serif; background: #0e1014; color: #e8eaed; }
    header { padding: 16px 20px; background: #161925; display: flex; align-items: center; justify-content: space-between; }
    h1 { margin: 0; font-size: 18px; letter-spacing: 0.3px; }
    .pill { padding: 6px 10px; background: #2d3651; border-radius: 999px; font-size: 12px; color: #8ab4f8; border: 1px solid #3a4668; }
    main { padding: 20px; display: grid; grid-template-columns: 2fr 1fr; gap: 16px; }
    .card { background: #161925; border: 1px solid #2d3651; border-radius: 12px; overflow: hidden; }
    .card header { background: #1c2030; border-bottom: 1px solid #2d3651; padding: 12px 14px; font-weight: 600; }
    .card .content { padding: 14px; }
    .stats { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
    .stat { background: #0e1014; border: 1px solid #2d3651; border-radius: 10px; padding: 10px; }
    .stat .label { font-size: 12px; color: #8ab4f8; margin-bottom: 4px; text-transform: uppercase; letter-spacing: 0.5px; }
    .stat .value { font-size: 18px; font-weight: 700; }
    img { width: 100%; height: auto; display: block; background: #0e1014; }
    footer { padding: 12px 20px; color: #7f8fab; font-size: 12px; }
    @media (max-width: 960px) { main { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>RealSense Debug Preview</h1>
      <div style="color:#7f8fab; font-size:12px;">Mode: Debug | HTTP preview on port {{ port }}</div>
    </div>
    <div class="pill">{{ width }}x{{ height }} @ {{ fps }}fps</div>
  </header>
  <main>
    <div class="card">
      <header>Live Preview</header>
      <div class="content">
        <img id="video" src="/video_feed" alt="Video stream unavailable">
      </div>
    </div>
    <div class="card">
      <header>Stream Metrics</header>
      <div class="content">
        <div class="stats">
          <div class="stat"><div class="label">Measured FPS</div><div class="value" id="fps">--</div></div>
          <div class="stat"><div class="label">Raw Rate (Mbps)</div><div class="value" id="raw">--</div></div>
          <div class="stat"><div class="label">MJPEG Rate (Mbps)</div><div class="value" id="mjpeg">--</div></div>
          <div class="stat"><div class="label">Frame Size (KB)</div><div class="value" id="size">--</div></div>
          <div class="stat"><div class="label">Resolution</div><div class="value">{{ width }}x{{ height }}</div></div>
          <div class="stat"><div class="label">RTMP Fallback</div><div class="value">{{ rtmp }}</div></div>
        </div>
      </div>
    </div>
  </main>
  <footer>Data refreshes every second. MJPEG bitrate is approximate.</footer>
  <script>
    async function refreshStats() {
      try {
        const res = await fetch('/stats');
        const data = await res.json();
        document.getElementById('fps').textContent = data.fps.toFixed(2);
        document.getElementById('raw').textContent = data.raw_mbps.toFixed(2);
        document.getElementById('mjpeg').textContent = data.mjpeg_mbps.toFixed(2);
        document.getElementById('size').textContent = data.avg_frame_kb.toFixed(1);
      } catch (e) {
        console.warn('stats refresh failed', e);
      }
    }
    setInterval(refreshStats, 1000);
    refreshStats();
  </script>
</body>
</html>
"""

def build_debug_app(shared_state, stop_event):
    # 创建 Flask 应用，提供 MJPEG 预览和实时指标
    app = Flask(__name__)

    def stats_snapshot():
        with shared_state["lock"]:
            frames = shared_state["frames"]
            start_ts = shared_state["start_ts"]
            sizes = list(shared_state["sizes"])
            latest_size = shared_state["latest_size"]
        elapsed = max(time.time() - start_ts, 1e-3)
        fps = frames / elapsed if frames > 0 else 0.0
        avg_size = (sum(sizes) / len(sizes)) if sizes else 0
        mjpeg_mbps = (avg_size * fps * 8) / 1_000_000 if fps > 0 else 0.0
        raw_mbps = (WIDTH * HEIGHT * 3 * 8 * fps) / 1_000_000 if fps > 0 else 0.0
        return {
            "fps": fps,
            "raw_mbps": raw_mbps,
            "mjpeg_mbps": mjpeg_mbps,
            "avg_frame_kb": avg_size / 1024 if avg_size else 0.0,
            "latest_frame_kb": latest_size / 1024 if latest_size else 0.0,
        }

    def get_latest_frame():
        with shared_state["lock"]:
            return shared_state["latest_frame"]

    @app.route("/")
    def index():
        return render_template_string(
            DEBUG_HTML,
            port=DEBUG_HTTP_PORT,
            width=WIDTH,
            height=HEIGHT,
            fps=FPS,
            rtmp=RTMP_URL,
        )

    @app.route("/stats")
    def stats():
        return jsonify(stats_snapshot())

    @app.route("/video_feed")
    def video_feed():
        def generate():
            while not stop_event.is_set():
                frame = get_latest_frame()
                if frame is None:
                    time.sleep(0.05)
                    continue
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                )
        return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")

    return app

def debug_capture_loop(shared_state, stop_event):
    # 调试模式采集循环：抓取彩色帧，编码为 JPEG，更新共享状态
    pipeline = None
    while not stop_event.is_set():
        if pipeline is None:
            try:
                print(" Initializing RealSense pipeline (debug)...")
                pipeline = rs.pipeline()
                config = rs.config()
                config.enable_stream(rs.stream.color, WIDTH, HEIGHT, rs.format.bgr8, FPS)
                pipeline.start(config)
                with shared_state["lock"]:
                    shared_state["start_ts"] = time.time()
                print("✅ RealSense pipeline started (debug)")
            except Exception as e:
                print(f"❌ Failed to start RealSense pipeline (debug): {e}", file=sys.stderr)
                pipeline = None
                time.sleep(2)
                continue

        try:
            frames = pipeline.wait_for_frames(timeout_ms=10000)
            color_frame = frames.get_color_frame()
            if not color_frame:
                continue

            image = np.asanyarray(color_frame.get_data())
            ok, encoded = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
            if not ok:
                print("⚠️ JPEG encode failed", file=sys.stderr)
                continue

            jpeg_bytes = encoded.tobytes()
            with shared_state["lock"]:
                shared_state["latest_frame"] = jpeg_bytes
                shared_state["latest_size"] = len(jpeg_bytes)
                shared_state["frames"] += 1
                shared_state["sizes"].append(len(jpeg_bytes))

        except RuntimeError as e:
            print(f"⚠️ RealSense frame error (debug): {e}", file=sys.stderr)
            # Reset pipeline to None so it will be reinitialized on next iteration
            # This prevents continuous failures from using a broken pipeline
            if pipeline:
                try:
                    pipeline.stop()
                except:
                    pass
            pipeline = None
            time.sleep(2)
            continue
        except Exception as e:
            print(f"❌ Unexpected capture error (debug): {e}", file=sys.stderr)
            # Reset pipeline on unexpected errors as well
            if pipeline:
                try:
                    pipeline.stop()
                except:
                    pass
            pipeline = None
            time.sleep(1)
            continue

    if pipeline:
        pipeline.stop()
        print(" Debug pipeline stopped.")

def run_debug_mode():
    # 启动采集线程与 HTTP 服务，用于局域网调试预览
    shared_state = {
        "latest_frame": None,
        "latest_size": 0,
        "frames": 0,
        "start_ts": time.time(),
        "sizes": deque(maxlen=240),
        "lock": threading.Lock(),
    }
    stop_event = threading.Event()

    capture = threading.Thread(
        target=debug_capture_loop,
        args=(shared_state, stop_event),
        daemon=True,
        name="Debug-Capture",
    )
    capture.start()

    app = build_debug_app(shared_state, stop_event)
    server = threading.Thread(
        target=app.run,
        kwargs={
            "host": DEBUG_HTTP_HOST,
            "port": DEBUG_HTTP_PORT,
            "debug": False,
            "threaded": True,
            "use_reloader": False,
        },
        daemon=True,
        name="Debug-HTTP",
    )
    server.start()

    print(f" Debug preview running at http://{DEBUG_HTTP_HOST}:{DEBUG_HTTP_PORT}")
    print(f" Open http://<LAN-IP>:{DEBUG_HTTP_PORT} to preview video stream.")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n Received KeyboardInterrupt, shutting down debug mode...")
    finally:
        stop_event.set()
        capture.join(timeout=5)
        print("✅ Debug mode stopped.")
# =============== End Debug HTTP preview ===============
def run_prod_mode():
    # 生产模式：维持原有 RealSense 采集 + FFmpeg 推流华为云
    ffmpeg_proc = create_ffmpeg_process()
    frame_queue = queue.Queue(maxsize=QUEUE_MAX_SIZE)

    # 启动写入线程
    writer = threading.Thread(
        target=writer_thread,
        args=(ffmpeg_proc, frame_queue),
        daemon=True,
        name="Frame-Writer"
    )
    writer.start()

    pipeline = None
    frame_count = 0

    try:
        while True:
            if pipeline is None:
                print(" Initializing RealSense pipeline...")
                pipeline = rs.pipeline()
                config = rs.config()
                config.enable_stream(rs.stream.color, WIDTH, HEIGHT, rs.format.bgr8, FPS)
                pipeline.start(config)
                print("✅ RealSense pipeline started")

            try:
                frames = pipeline.wait_for_frames(timeout_ms=10000)
                color_frame = frames.get_color_frame()
                if not color_frame:
                    continue

                image = np.asanyarray(color_frame.get_data())
                frame_bytes = image.tobytes()

                # 尝试放入队列（非阻塞）
                try:
                    frame_queue.put_nowait(frame_bytes)
                    # 说明：逐帧打印会导致控制台刷新过快，默认关闭。
                    # 如需调试帧写入节奏，可临时取消注释。
                    # print(f"✅ Enqueued frame {frame_count}, shape={image.shape}")
                    frame_count += 1
                except queue.Full:
                    print("⚠️ Queue full, dropping frame", file=sys.stderr)
                    continue

            except RuntimeError as e:
                print(f"⚠️ RealSense frame error: {e}", file=sys.stderr)
                # Reset pipeline to None so it will be reinitialized on next iteration
                # This prevents continuous failures from using a broken pipeline
                if pipeline:
                    try:
                        pipeline.stop()
                    except:
                        pass
                pipeline = None
                time.sleep(2)
                continue

    except KeyboardInterrupt:
        print("\n Received KeyboardInterrupt, shutting down...")
    except Exception as e:
        print(f"❌ Unexpected error: {e}", file=sys.stderr)
    finally:
        print(" Cleaning up...")
        if pipeline:
            pipeline.stop()
        # 通知写入线程退出
        try:
            frame_queue.put_nowait(None)
        except queue.Full:
            pass
        writer.join(timeout=3)
        ffmpeg_proc.terminate()
        try:
            ffmpeg_proc.wait(timeout=5)
        except sp.TimeoutExpired:
            ffmpeg_proc.kill()
        print("✅ Cleanup complete.")

def parse_args():
    import argparse

    parser = argparse.ArgumentParser(
        description="RealSense RTMP/HTTP streamer with prod and debug modes."
    )
    parser.add_argument(
        "--mode",
        choices=["prod", "debug"],
        default=DEFAULT_MODE,
        help="prod: push to RTMP (Huawei Cloud). debug: local HTTP preview on port 8184.",
    )
    # 允许外部（例如 main.py）通过命令行覆盖关键参数，便于在不同环境部署
    parser.add_argument(
        "--rtmp-url",
        type=str,
        default="",
        help="prod 模式 RTMP 推流地址；为空则使用脚本内 RTMP_URL 默认值。",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=0,
        help="采集宽度；为 0 则使用脚本内默认 WIDTH。",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=0,
        help="采集高度；为 0 则使用脚本内默认 HEIGHT。",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=0,
        help="采集帧率；为 0 则使用脚本内默认 FPS。",
    )
    parser.add_argument(
        "--debug-http-host",
        type=str,
        default="",
        help="debug 模式 HTTP 预览监听地址；为空则使用脚本内默认 DEBUG_HTTP_HOST。",
    )
    parser.add_argument(
        "--debug-http-port",
        type=int,
        default=0,
        help="debug 模式 HTTP 预览监听端口；为 0 则使用脚本内默认 DEBUG_HTTP_PORT。",
    )
    return parser.parse_args()

def main():
    # 允许命令行覆盖 DEFAULT_MODE，便于快速切换
    args = parse_args()
    mode = args.mode.lower()
    # 注意：为了尽量少改动原有业务逻辑，采用“覆盖全局配置变量”的方式注入参数
    # 这样 run_prod_mode/run_debug_mode/create_ffmpeg_process 等函数无需改签名
    global RTMP_URL, WIDTH, HEIGHT, FPS, DEBUG_HTTP_HOST, DEBUG_HTTP_PORT
    if getattr(args, "rtmp_url", ""):
        RTMP_URL = args.rtmp_url
    if getattr(args, "width", 0):
        WIDTH = int(args.width)
    if getattr(args, "height", 0):
        HEIGHT = int(args.height)
    if getattr(args, "fps", 0):
        FPS = int(args.fps)
    if getattr(args, "debug_http_host", ""):
        DEBUG_HTTP_HOST = args.debug_http_host
    if getattr(args, "debug_http_port", 0):
        DEBUG_HTTP_PORT = int(args.debug_http_port)
    print(f" Starting in {mode} mode...")
    if mode == "prod":
        run_prod_mode()
    else:
        run_debug_mode()

if __name__ == "__main__":
    main()

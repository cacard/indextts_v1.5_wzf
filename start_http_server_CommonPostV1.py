
import json
import os
import threading
import traceback
import tempfile
from email.parser import BytesParser
from email.policy import default
#from http.server import BaseHTTPRequestHandler, HTTPServer
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
import time
import argparse
from demo import MyDemo


'''
===============================================================
CommonPostV1 通用post接口

支持 http-get 本机
/tts
支持 http-post
/tts2
/tts_post
/tts_common_post_v1
支持
/last_post_time         获取最后的活跃推理时间点
支持
/unload

- post方式
- 通用 支持跨机器调用 因为用的是post
- 参数统一化 只有:text|prompt_wav|save_path
- Mac|Win都部署(可以是不同的模型) 但是接口要全一致 可以相互调用

添加 /tts_common_post_v1 接口 支持直接上传音频数据、返回音频数据 不要路径

===============================================================
'''


HOST = "0.0.0.0"
PORT = 8015

# ------------------------------------
# 启动时加载模型?
ENABLE_LOAD_ON_START = True

# ------------------------------------
# 最大上传大小：100 MB
MAX_CONTENT_LENGTH = 100 * 1024 * 1024

# ------------------------------------
# 空闲 N 秒可以作为 【可锁定】使用
IDLE_SECONDS_AS_CAN_USE = 60 * 2 

class TTSRequestHandler(BaseHTTPRequestHandler):
    
    # 记录最后一次 post 请求时间点
    last_post_time = 0
    
    # http-get 时间
    last_get_time = 0
    
    # post or get 时间
    # 推理前和推理后都要更新一次
    last_time = 0
    
    # 最后一次请求的客户名称
    last_client_name = ''
    
    # 推理次数
    infer_count = 0
    
    # 异常次数
    infer_error_count = 0

    def _send_json(self, status_code, payload):
        body = json.dumps(
            payload, ensure_ascii=False
        ).encode("utf-8")

        self.send_response(status_code)
        self.send_header(
            "Content-Type", "application/json; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_audio(self, audio_data):
        """直接返回 WAV 音频二进制数据"""
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header(
            "Content-Disposition",
            'inline; filename="tts_output.wav"'
        )
        self.send_header(
            "Content-Length", str(len(audio_data))
        )
        self.end_headers()
        self.wfile.write(audio_data)

    def _get_save_path(self, save_path):
        if not save_path:
            return None

        save_path = os.path.expanduser(save_path)

        if not os.path.isabs(save_path):
            save_path = os.path.abspath(save_path)

        return save_path

    # -------------------------------------
    # GET: /tts 和 /unload / last_post_time / last_time / test
    # -------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        
        if parsed.path == "/test":
            print(f'-------------------------------------------------- /test')
            self._send_json(200, {
                "status": "success",
                "last_time": TTSRequestHandler.last_time,
                "client_name" : TTSRequestHandler.last_client_name,
                "can_use": 1, # 总是返回1
            })
            return
        
        if parsed.path == "/lock":
            print(f'-------------------------------------------------- /lock')
            diff_s = time.time() - TTSRequestHandler.last_time
            can_use = diff_s > IDLE_SECONDS_AS_CAN_USE
            if can_use:
                ### 立刻更新 last_time 防止其他人使用
                TTSRequestHandler.last_time = time.time() + 60 # 多给出60秒的准备时间
                print(f'=>可lock')
            else:
                print(f'=>不可lock diff_s:{diff_s}')
            self._send_json(200, {
                "status": "success",
                "can_use": 1 if can_use else 0,
                "diff_s":diff_s,
                "last_time": TTSRequestHandler.last_time,
                "client_name" : TTSRequestHandler.last_client_name,
            })
            return
        
        if parsed.path == "/last_time":
            print(f'-------------------------------------------------- /last_time')
            self._send_json(200, {
                "status": "success",
                "last_time": TTSRequestHandler.last_time,
                "client_name" : TTSRequestHandler.last_client_name,
            })
            return
        
        if parsed.path == "/last_post_time":
            print(f'-------------------------------------------------- /last_post_time')
            self._send_json(200, {
                "status": "success",
                "last_time": TTSRequestHandler.last_post_time
            })
            return

        if parsed.path == "/last_get_time":
            print(f'-------------------------------------------------- /last_get_time')
            self._send_json(200, {
                "status": "success",
                "last_time": TTSRequestHandler.last_get_time
            })
            return

        if parsed.path == "/unload":
            print(f'-------------------------------------------------- /unload')
            try:
                MyDemo.unload()
                self._send_json(200, {
                    "status": "success",
                    "message": "TTS model unloaded."
                })
            except Exception as exc:
                self._send_json(500, {
                    "error": "internal_error",
                    "message": str(exc)
                })
            return

        if parsed.path != "/tts":
            self._send_json(404, {
                "error": "Not Found",
                "message": "Use /tts, /tts2 or /unload."
            })
            return

        print(f'-------------------------------------------------- /tts')
        print(f'已推理:{TTSRequestHandler.infer_count}  错误数量:{TTSRequestHandler.infer_error_count}')
        params = parse_qs(parsed.query)

        prompt_wav = params.get("prompt_wav", [None])[0]
        text = params.get("text", [None])[0]
        save_path = params.get("save_path", [None])[0]
        print(f'text: \t {text}')
        print(f'prompt_wav: \t {prompt_wav}')
        print(f'save_path: \t {save_path}')

        if not prompt_wav:
            print(f'【error】prompt_wav is empty')
            self._send_json(400, {
                "error": "missing_parameter",
                "message": "prompt_wav is required."
            })
            return

        if not text:
            print(f'【error】text is empty')
            self._send_json(400, {
                "error": "missing_parameter",
                "message": "text is required."
            })
            return

        prompt_wav = os.path.abspath(
            os.path.expanduser(prompt_wav)
        )

        if not os.path.isfile(prompt_wav):
            print(f'【error】prompt_wav is not file:{prompt_wav}')
            self._send_json(400, {
                "error": "invalid_parameter",
                "message": (
                    f"prompt_wav file does not exist: {prompt_wav}"
                )
            })
            return

        save_path = self._get_save_path(save_path)

        try:
            TTSRequestHandler.infer_count += 1
            TTSRequestHandler.last_get_time = time.time()
            TTSRequestHandler.last_time = time.time()
            output_path = MyDemo.gen_single(
                prompt_wav,
                text,
                save_path=save_path
            )
            TTSRequestHandler.last_time = time.time()
            

            self._send_json(200, {
                "status": "success",
                "output_path": output_path
            })

        except Exception as exc:
            TTSRequestHandler.infer_error_count += 1
            print(f'----------------------------------------- error START')
            print(f'{exc}')
            print(f'----------------------------------------- error E/N/D')
            self._send_json(500, {
                "error": "internal_error",
                "message": str(exc),
                "traceback": traceback.format_exc()
            })

    # -------------------------------------
    # POST: /tts_common_post_v1
    # -------------------------------------
    def do_POST(self):
        parsed = urlparse(self.path)

        # ================================================
        # 检查 path
        # 支持:
        # /tts2
        # /tts_post
        # /tts_common_post_v1
        if not ( parsed.path == "/tts_common_post_v1" or parsed.path == "/tts2" or parsed.path == "/tts_post"):
            self._send_json(404, {
                "error": "Not Found",
                "message": "Use POST /tts_common_post_v1"
            })
            return

        print(f'-------------------------------------------------- {parsed.path}')
        print(f'已推理:{TTSRequestHandler.infer_count}  错误数量:{TTSRequestHandler.infer_error_count}')
        # ================================================
        # 检查 Content-Type
        content_type = self.headers.get("Content-Type", "")
        if not content_type.startswith("multipart/form-data"):
            print(f'【error】Content-Type must be multipart/form-data.')
            self._send_json(400, {
                "error": "invalid_content_type",
                "message": (
                    "Content-Type must be multipart/form-data."
                )
            })
            return

        # ================================================
        # 检查上传大小
        content_length = self.headers.get("Content-Length")
        if not content_length:
            print(f'【error】Content-Length is required.')
            self._send_json(400, {
                "error": "missing_content_length",
                "message": "Content-Length is required."
            })
            return

        try:
            content_length = int(content_length)
        except ValueError:
            print(f'【error】Invalid Content-Length.')
            self._send_json(400, {
                "error": "invalid_content_length",
                "message": "Invalid Content-Length."
            })
            return

        if content_length <= 0:
            print(f'【error】Invalid Content-Length <= 0')
            self._send_json(400, {
                "error": "empty_request",
                "message": "Request body is empty."
            })
            return

        if content_length > MAX_CONTENT_LENGTH:
            print(f'【error】Invalid Content-Length > 100 MB')
            self._send_json(413, {
                "error": "payload_too_large",
                "message": "Maximum upload size is 100 MB."
            })
            return

        # ================================================
        # 读取 multipart 请求体
        try:
            body = self.rfile.read(content_length)

            # 构造 MIME 消息头，供标准库解析 multipart
            mime_data = (
                f"Content-Type: {content_type}\r\n"
                "MIME-Version: 1.0\r\n"
                "\r\n"
            ).encode("ascii") + body

            msg = BytesParser(
                policy=default
            ).parsebytes(mime_data)

            if not msg.is_multipart():
                self._send_json(400, {
                    "error": "invalid_multipart",
                    "message": "Invalid multipart request."
                })
                return

            prompt_wav_data = None
            text = None
            save_path = None
            client_name = None

            for part in msg.iter_parts():

                field_name = part.get_param(
                    "name",
                    header="content-disposition"
                )

                if not field_name:
                    continue

                data = part.get_payload(decode=True)

                if field_name == "prompt_wav":
                    prompt_wav_data = data
                elif field_name == "text":
                    if data:
                        text = data.decode("utf-8").strip() # type: ignore
                elif field_name == "save_path":
                    save_path = data.decode("utf-8").strip() # type: ignore
                elif field_name == "client_name":
                    client_name = data.decode("utf-8").strip() # type: ignore
                    pass

        except Exception as exc:
            print(f'【error】{exc}')
            self._send_json(400, {
                "error": "invalid_request",
                "message": str(exc)
            })
            return

        # ================================================
        # 参数验证
        if not prompt_wav_data:
            self._send_json(400, {
                "error": "missing_parameter",
                "message": "prompt_wav file is required."
            })
            return

        if not text:
            self._send_json(400, {
                "error": "missing_parameter",
                "message": "text is required."
            })
            return

        save_path = self._get_save_path(save_path)

        # ================================================
        # 将上传的音频写入临时 WAV 文件
        temp_prompt_wav = None
        try:
            with tempfile.NamedTemporaryFile(
                suffix=".wav",
                delete=False
            ) as temp_file:
                temp_prompt_wav = temp_file.name
                temp_file.write(prompt_wav_data) # type: ignore

            # -----------------------------------------------
            # print params
            print(f'content_type:       {content_type}')
            print(f'content_length:     {content_length}')
            #print(f'prompt_wav_data:    {prompt_wav_data}')
            print(f'text:               {text}')
            print(f'save_path:          {save_path}')
            print(f'client_name:        {client_name}')

            # 记录时间
            TTSRequestHandler.last_post_time = time.time()
            TTSRequestHandler.last_time = time.time()
            TTSRequestHandler.last_client_name = client_name
            # 调用原有推理函数
            output_path = MyDemo.gen_single(
                temp_prompt_wav,
                text,
                save_path=save_path
            )
            TTSRequestHandler.infer_count += 1
            TTSRequestHandler.last_time = time.time()
            TTSRequestHandler.last_client_name = client_name

            # 读取推理结果音频
            time.sleep(0.1)
            if not output_path or not os.path.isfile(output_path):
                # ----------------------------------------------------
                # 生成失败
                # raise FileNotFoundError(
                #     f"Generated audio file not found: {output_path}"
                # )
                print(f"Generated audio file not found: {output_path}")
                TTSRequestHandler.infer_error_count += 1
                self._send_json(200, {"message":"not success",})
                return

            with open(output_path, "rb") as f:
                audio_data = f.read()
            # HTTP 响应直接返回音频数据
            self._send_audio(audio_data)

        except Exception as exc:
            TTSRequestHandler.infer_error_count += 1
            self._send_json(500, {
                "error": "internal_error",
                "message": str(exc),
                "traceback": traceback.format_exc()
            })
            

        finally:
            # 清理临时参考音频
            if temp_prompt_wav and os.path.isfile(
                temp_prompt_wav
            ):
                try:
                    os.remove(temp_prompt_wav)
                except OSError:
                    pass

    def log_message(self, format, *args):
        return


def dump_state():
    while True:
        time.sleep(3)
        print(f'############################################################################# —— {time.time()}')
        print(f'## 距离上次请求:           {(time.time()-TTSRequestHandler.last_time):.2f}秒  ')
        print(f'## 上次客户名称:           {TTSRequestHandler.last_client_name}    ')
        print(f'## 推理次数:               {TTSRequestHandler.infer_count}')
        print(f'## 推理错误:               {TTSRequestHandler.infer_error_count}')
        print(f'#############################################################################')
    pass

def run_server(host=HOST, port=PORT):
    server = ThreadingHTTPServer(
        (host, port),################
        TTSRequestHandler
    )

    print(f'-----------------------------------------------')
    print(f'启动 index tts 1.5 wzf')
    print(f"Starting HTTP server on http://{host}:{port}")
    print("=>   GET  /tts                        【仅本机调用 / GET方式 / 传递音频路径】")
    print("=>   POST /tts2                       【局域网任意调用 / POST方式 / 传递文件】")
    print("=>   POST /tts_post                   【局域网任意调用 / POST方式 / 传递文件】")
    print("=>   POST /tts_common_post_v1         【局域网任意调用 / POST方式 / 传递文件】")
    print("=>   GET  /unload                     【卸载】")
    print('=>   GET /last_post_time              【最后调用/tts_common_post_v1】时间点 time.time()')
    print('=>   GET /last_time                   【最后调用推理】时间点 time.time()')
    print('=>   GET /lock                        【可用性检查并锁定】')
    print('=>   GET /test                        【可用性检查 能正常请求就行】')
    print('/last_post_time {"status": "success", "last_time": 0}')
    print(f'-----------------------------------------------')

    if ENABLE_LOAD_ON_START:
        try:
            MyDemo.load()
        except Exception as e:
            print(e)

    tState = threading.Thread(target=dump_state)
    tState.start()

    try:
        server.serve_forever()
        tState.join()
    except KeyboardInterrupt:
        print("Shutting down server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    
    parser = argparse.ArgumentParser(description="示例程序")
    
    # parser.add_argument("name", help="名字")                      # 位置参数
    # parser.add_argument("-n", "--count", type=int, default=1, help="重复次数")
    # parser.add_argument("--verbose", action="store_true", help="输出详细信息")
    
    parser.add_argument("-p", "--port", type=int, default=PORT, help="重复次数")
    args = parser.parse_args()
    
    print(f'args port:{args.port}')
    time.sleep(3)
    
    run_server(port = args.port)

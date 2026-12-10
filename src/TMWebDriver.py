
import json
import queue
import socket
import threading
import time
import traceback
import uuid

import bottle
from bottle import request
import requests
from simple_websocket_server import WebSocket, WebSocketServer 


def safe_print(*a, **k):
    try:
        print(*a, **k)
    except:
        pass 

# 11
class Session:
    def __init__(self, session_id: str, info, client: WebSocket | queue.Queue | None =None) -> None:
        self.id = session_id
        self.info = info
        self.connect_at = time.time()
        self.disconnect_at = None
        self.type: str = info.get('type', 'ws')
        self.ws_client = client if self.type in ('ws', 'ext_ws') else None
        self.http_queue = client if self.type == 'http' else None

    @property
    def url(self) -> str:
        return self.info.get('url', '')

    def is_active(self):
        if self.type == 'http' and time.time() - self.connect_at > 60:
            self.mark_disconnected()
        return self.disconnect_at is None

    def reconnect(self, client, info):
        self.info = info
        self.type = info.get('type', 'ws')
        if self.type in ('ws', 'ext_ws'):
            self.ws_client = client
            self.http_queue = None 
        elif self.type == 'http':
            self.http_queue = client
        self.connect_at = time.time()
        self.disconnect_at = None

    def mark_disconnected(self):
        if self.disconnect_at is None:
            safe_print(f"Tab disconnected: {self.url} (Session: {self.id})")
        self.disconnect_at = time.time()

# 40
class TMWebDriver:
    def __init__(self, host: str = '127.0.0.1', port = 18765) -> None:
        self.host = host
        self.port = port
        self.sessions = {}
        self.results = {}
        self.acks = {}
        self.default_session_id = None
        self.latest_session_id = None
        self.is_remote = socket.socket().connect_ex((host, port+1,)) == 0
        if not self.is_remote:
            self.start_ws_server()
            self.start_http_server()
        else:
            self.remote = f'http://{self.host}:{self.port}/link'

    def start_http_server(self):
        # 微型http服务器
        self.app = app = bottle.Bottle()

        @app.hook('before_request')
        def reject_web_origin():
            if request.headers.get('Origin'):
                bottle.abort(403)

        @app.route('/api/longpoll', method=['GET', 'POST']) # type: ignore
        def long_poll():
            data = request.json
            session_id = data.get('sessionId')
            session_info = {'url': data.get('url'), 'title': data.get('title', ''), 'type': 'http'}
            if session_id not in self.sessions:
                session = Session(session_id=session_id, info=session_info, client=queue.Queue())
                safe_print(f"Browser http connected: {session.url} (Session: {session_id})")
                self.sessions[session_id] = session
            session = self.sessions[session_id]
            if session.disconnect_at is not None and session.type != 'http':
                session.reconnect(queue.Queue(), session_info)
            session.disconnect_at = None
            if session.type == 'http':
                msgQ = session.http_queue
            else:
                return json.dumps({'id':'', 'ret': 'use_ws'})
            session.connected_at = start_time = time.time()
            while time.time() - start_time < 5:
                try:
                    msg = msgQ.get(timeout=0.2)
                    try:
                        self.acks[json.loads(msg).get('id', '')] = True
                    except Exception:
                        traceback.print_exc()
                    return msg
                except queue.Empty:
                    continue
            return json.dumps({'id': '', 'ret': 'next long-poll'})

        @app.route('/api/result', method=['GET', 'POST']) # type: ignore
        def result():
            data = request.json
            id = data.get('id')
            if data.get('type') == 'result':
                self.results[id] = {'success': True, 'data': data.get('result'), 'newTabs': data.get('newTab', [])}
            elif data.get('type') == 'error':
                self.results[id] = {'success': False, 'data': data.get('error'), 'newTabs': data.get('newTab', [])}
            return 'ok'

        @app.route('/link', method=['GET', 'POST']) # type: ignore
        def link():
            data = request.json
            cmd = data.get('cmd')
            if 'get_all_sessions' == cmd:
                return json.dumps({'r': self.get_all_sessions()}, ensure_ascii=False)
            if 'find_session' == cmd:
                url_pattern = data.get('url_pattern')
                return json.dumps({'r': self.find_session(url_pattern)}, ensure_ascii=False)
            if 'execute_js' == cmd:
                session_id = data.get('sessionId')
                code = data.get('code')
                timeout = float(data.get('timeout', 10.0))
                try:
                    result = self.execute_js(code, timeout=timeout, session_id=session_id)
                except Exception as e:
                    return json.dumps({'r': {'error': str(e)}}, ensu =False)
                try:
                    safe_print('[remote result]', (str(code)[:50] + ' RESULT: ' + str(result)[:50]).replace('\n', ' '))
                except Exception:
                    pass
                return json.dumps({'r': result}, ensure_ascii=False)
            return 'ok'
        
        def run():
            from socketserver import ThreadingMixIn
            from wsgiref.simple_server import (
                WSGIRequestHandler,
                WSGIServer,
                make_server,
            )
            class _T(ThreadingMixIn, WSGIServer):
                pass
            class _H(WSGIRequestHandler):
                def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
                    pass
            make_server(self.host, self.port+1, app, server_class=_T, handler_class=_H).serve_forever()
        http_thread = threading.Thread(target=run, daemon=True)
        http_thread.start()

    def clean_sessions(self):
        sessionids = list(self.sessions.keys())
        for sessionid in sessionids:
            session = self.sessions[sessionid]
            if not session.is_active() and time.time() - session.disconnect_at > 600:
                del self.sessions[sessionid]

    def start_ws_server(self):
        driver = self
        class JSExecutor(WebSocket):
            def handle(self) -> None:
                try:
                    data = json.loads(self.data)
                    if data.get('type') == 'ready':
                        session_id = data.get('sessionId')
                        session_info = {'url': data.get('url'), 'title': data.get('title', ''), 'connected_at': time.time(), 'type': 'ws'}
                        driver._register_client(session_id, self, session_info)
                    elif data.get('type') in ['ext_ready', 'tabs_update']:
                        tabs = data.get('tabs', [])
                        current_tab_ids = {str(tab['id']) for tab in tabs}
                        safe_print(f"Received tabs update: {current_tab_ids}")
                        for session_id in list(driver.sessions.keys()):
                            session = driver.sessions[session_id]
                            if session.type == 'ext_ws' and session_id not in current_tab_ids:
                                session.mark_desconnected()
                        for tab in tabs:
                            session_id = str(tab['id'])
                            session_info = {'url': tab.get('url'), 'title': tab.get('title', ''), 'connected_at': time.time(), 'type': 'ext_ws'}
                            session = driver.sessions.get(session_id)
                            if session and session.is_active():
                                session.info = session_info
                            else:
                                driver._register_client(session_id, self, session_info)
                    elif data.get('type') == 'ack':
                        driver.acks[data.get('id', '')] = True
                    elif data.get('type') == 'result':
                        driver.results[data.get('id')] = {'success': True, 'data': data.get('result'), 'newTabs': data.get('newTabs', [])}
                    elif data.get('type') == 'error':
                        driver.results[data.get('id')] = {'success': False, 'data': data.get('error'), 'newTabs': data.get('newTabs', [])}
                except Exception as e:
                    safe_print(f"Error handling message: {e}")
                    if hasattr(self, 'data'):
                        safe_print(self.data)

            def connected(self):
                (f"New connection from {self.address}")

            def handle_close(self):
                safe_print(f"WS Connection closed: {self.address}")
                driver._unregister_client(self)


        self.server = WebSocketServer(self.host, self.port, JSExecutor)
        server_thread = threading.Thread(target=self.server.serve_forever)
        server_thread.daemon = True 
        server_thread.start()
        safe_print(f"WebSocket server running on ws://{self.host}:{self.port}")

    def _register_client(self, session_id: str, client: WebSocket, session_info) -> None:
        is_new_session = session_id not in self.sessions

        if is_new_session:
            session = Session(session_id=session_id, info=session_info, client=client)
            self.sessions[session_id] = session
            safe_print(f"New tab connected: {session.url} (Session: {session_id})")
        else:
            session = self.sessions[session_id]
            session.reconnect(client, session_info)
            safe_print(f"Tab reconnected: {session.url} (Session: {session_id})")

        self.latest_session_id = session_id
        if self.default_session_id is None:
            self.default_session_id = session_id

    def _unregister_client(self, client: WebSocket) -> None:
        for session in self.sessions.values():
            if session.ws_client == client:
                session.mark_disconnected()

    def execute_js(self, code, timeout, session_id=None):
        if session_id is None:
            session_id = str(self.default_session_id)
        if self.is_remote:
            safe_print('remote_execute_js')
            response = self._remote_cmd({'cmd': 'execute_js', 'sessionId': session_id, 'code': code, 'timeout': str(timeout)}).get('r', {})
            if response.get('error'):
                raise Exception(response['error'])
            return response

        session = self.sessions.get(session_id)
        if not session or not session.is_active():
            time.sleep(3)
            session = self.sessions.get(session_id)
            if not session or not session.is_active():
                alive_sessions = [s for s in self.sessions.values() if s.is_active()]
                if alive_sessions:
                    session = alive_sessions[0]
                    safe_print(f"会话 {session_id} 未连接, 自动切换到最新活动会话: {session.id}")
                    session_id = self.default_session_id = session.id
                if not session or not session.is_active():
                    raise ValueError(f"会话ID {session_id} 未连接")

        tp = session.type
        if tp not in('ws', 'http', 'ext_ws'):
            raise ValueError(f"Unsupported session type: {tp}")
        exec_id = str(uuid.uuid4())
        payload_dict = {'id': exec_id, 'code': code}
        if tp == 'ext_ws':
            payload_dict['tabId'] = int(session.id)
        payload = json.dumps(payload_dict)

        if tp in ('ws', 'ext_ws'):
            session.ws_client.send_message(payload)
        elif tp == 'http':
            session.http_queue.put(payload)

        start_time = time.time()
        self.clean_sessions()
        hasjump = acked = False

        while exec_id not in self.results:
            time.sleep(0.2)
            if not acked and exec_id in self.acks:
                acked = True
                start_time = time.time()
            if tp in ('ws', 'ext_ws',):
                if not session.is_active():
                    hasjump = True
                if hasjump and session.is_active():
                    return {'result': f"Session {session_id} reloaded.", 'closed': 1}
            if time.time() - start_time > timeout:
                if tp in ('ws', 'ext_ws'):
                    if hasjump:
                        return {'result': f"Session {session_id} reloaded and new page is loading...", 'closed': 1}
                    if acked:
                        return {'result': f"No response data in {timeout}s (ACK received, script may still be running)"}
                    return {'result': f"No response data im {timeout}s (no ACK, script may not have been delivered)"}
                elif tp == 'http':
                    if acked:
                        return {'result': f"Session {session_id} no response in {timeout}s (delivered but no result)"}
                    return {'result': f"Session {session_id} no response in {timeout}s (script not polled)"}

        result = self.results.pop(session_id)
        if exec_id in self.acks:
            self.acks.pop(exec_id)
        if not result['success']:
            raise Exception(result['data']) 
        rr = {'data': result['data']}
        newtabs = result.get('newTabs', [])
        [x.pop('ts', None) for x in newtabs]
        if newtabs:
            rr['newTabs'] = newtabs
        return rr

    def _remote_cmd(self, cmd):
        try:
            return requests.post(self.remote, headers={'Content-Type': 'application/json'}, json=cmd, timeout=30).json()
        except (ConnectionError, requests.exceptions.ConnectionError):
            raise ConnectionError('TMWebDriver master 未运行, 看 tmwebdriver_sop 后台启动一个TMWebDriver')

    def get_all_sessions(self):
        if self.is_remote:
            return self._remote_cmd({'cmd': 'get_all_sessions'}).get('r', [])
        return [{'id': session.id, **session.info} for session in self.sessions.values()]

    def get_session_dict(self):
        return {session['id']: session['url'] for session in self.sessions.values()}
    
    def find_session(self, url_pattern: str):
        if url_pattern == '':
            session =self.sessions.get(self.latest_session_id)
            return [(session.id, session.info)] if session else []

        matching_sessions = []
        for session in self.sessions.values():
            if not session.is_active():
                continue
            if 'url' in session.info and url_pattern in session.info['url']:
                matching_sessions.append((session.id, session.info))
        return matching_sessions

    def set_session(self, url_pattern: str) -> bool:
        if self.is_remote:
            matched = self._remote_cmd({'cmd': 'find_session', 'url_pattern': url_pattern}).get('r', [])
        else:
            matched = self.find_session(url_pattern=url_pattern)

        if not matched:
            return safe_print(f"警告：未找到URL包含'{url_pattern}'的会话")
        if len(matched) > 1:
            safe_print(f"警告：找到度过URL包含'{url_pattern}' 的会话，选择第一个")
        self.default_session_id, info = matched[0]
        safe_print(f"成功设置默认会话: {self.default_session_id}: {info['url']}")
        return self.default_session_id

    def jump(self, url, timeout=10):
        self.execute_js(f"widow.location.href='{url}", timeout=timeout)

if '__main__' == __name__:
    driver = TMWebDriver(host='127.0.0.1', port=18765)   
    
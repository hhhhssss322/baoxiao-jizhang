"""本地模拟飞书接口，用来在 Mac 上测试快捷指令发出的请求格式。python3 tools/mock_feishu.py"""
import http.server, json
from urllib.parse import urlparse

TABLES = {"items": [{"name": "流水", "table_id": "tblLEDGER"}, {"name": "项目", "table_id": "tblPROJ"}]}
PROJECTS = {"items": [{"record_id": "r1", "fields": {"项目名称": "测试A", "状态": "进行中"}},
                      {"record_id": "r2", "fields": {"项目名称": "测试B", "状态": "已结清"}},
                      {"record_id": "r3", "fields": {"项目名称": "测试C"}}]}


class H(http.server.BaseHTTPRequestHandler):
    def reply(self, data):
        out = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json; charset=utf-8"); self.end_headers(); self.wfile.write(out)

    def log(self, info):
        print(json.dumps(info, ensure_ascii=False), flush=True)

    def do_GET(self):
        p = urlparse(self.path).path
        self.log({"GET": self.path, "auth": self.headers.get("Authorization")})
        if p.endswith("/tables"):
            return self.reply({"code": 0, "msg": "success", "data": TABLES})
        if p.endswith("/tblPROJ/records"):
            return self.reply({"code": 0, "msg": "success", "data": PROJECTS})
        self.reply({"code": 404, "msg": "unknown " + p})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); raw = self.rfile.read(n)
        ct = self.headers.get("Content-Type", ""); p = urlparse(self.path).path
        info = {"POST": p, "ct": ct.split(";")[0], "auth": self.headers.get("Authorization")}
        if "multipart" in ct:
            b = ct.split("boundary=")[1].strip('"').encode(); parts = {}
            for part in raw.split(b"--" + b)[1:-1]:
                head, _, data = part.partition(b"\r\n\r\n"); data = data[:-2]
                name = head.decode(errors="replace").split('name="')[1].split('"')[0]
                parts[name] = data.decode() if len(data) < 200 else f"<{len(data)} bytes {data[:3].hex()}>"
            info["form"] = parts
            ok = parts.get("size", "").isdigit() and parts["file"].startswith(f"<{parts['size']} bytes")
            info["size_matches_file"] = ok
            self.log(info)
            return self.reply({"code": 0, "msg": "success", "data": {"file_token": "boxMOCK123"}})
        body = raw.decode(errors="replace")
        try:
            info["json"] = json.loads(body)
        except Exception as e:
            info["BAD_JSON"] = f"{e}: {body}"
        self.log(info)
        if p.endswith("tenant_access_token/internal"):
            return self.reply({"code": 0, "msg": "ok", "tenant_access_token": "t-mock", "expire": 7200})
        if "BAD_JSON" in info:
            return self.reply({"code": 1254000, "msg": "bad json"})
        return self.reply({"code": 0, "msg": "success", "data": {"record": {"record_id": "recMOCK"}}})

    def log_message(self, *a):
        pass


http.server.HTTPServer(("127.0.0.1", 8765), H).serve_forever()

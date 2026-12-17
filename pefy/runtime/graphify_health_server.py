#!/usr/bin/env python3
import json, os, shutil, subprocess, tempfile, threading, time
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STARTED_AT=time.time()
RESULT={"status":"initializing","graphify":{},"providers":{}}
CHECK_LOCK=threading.Lock()

def verify_graphify():
    binary=shutil.which("graphify")
    result={"installed":bool(binary),"version_pin":os.getenv("GRAPHIFY_VERSION","unknown"),"execution_verified":False,"graph_json_created":False}
    if not binary:
        return result
    try:
        with tempfile.TemporaryDirectory(prefix="pefy-graphify-") as td:
            root=Path(td)
            shutil.copy("/opt/pefy/fixture.py",root/"fixture.py")
            proc=subprocess.run([binary,str(root)],cwd=td,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=120,env={k:v for k,v in os.environ.items() if k in ("PATH","LANG","LC_ALL","HOME")})
            candidates=[root/"graphify-out"/"graph.json",Path(td)/"graphify-out"/"graph.json"]
            created=any(p.exists() for p in candidates)
            result.update({"exit_code":proc.returncode,"graph_json_created":created,"execution_verified":proc.returncode==0 and created,"diagnostic_tail":"self-test completed"})
    except subprocess.TimeoutExpired:
        result["diagnostic_tail"]="Graphify self-test timed out."
    except Exception as e:
        result["diagnostic_tail"]=type(e).__name__
    return result

def run_checks():
    if not CHECK_LOCK.acquire(blocking=False):
        return
    try:
        _run_checks()
    finally:
        CHECK_LOCK.release()

def _run_checks():
    RESULT["graphify"]=verify_graphify()
    RESULT["providers"]={}  # External probes disabled; explicit governed worker required.
    RESULT["status"]="ok" if RESULT["graphify"].get("execution_verified") else "degraded"
    RESULT["checked_at_unix"]=int(time.time())
    # No persistent diagnostic file: runtime supports read-only root filesystem.
    print("PEFY graphify/provider checks: "+json.dumps({
      "status":RESULT["status"],
      "graphify_execution_verified":RESULT["graphify"].get("execution_verified"),
      "graph_json_created":RESULT["graphify"].get("graph_json_created"),
      "provider_credentials":{k:v.get("credential_present",v.get("configured")) for k,v in RESULT["providers"].items()}
    },sort_keys=True),flush=True)

class H(BaseHTTPRequestHandler):
    def sendj(self,code,obj):
        raw=json.dumps(obj,indent=2,sort_keys=True).encode()
        self.send_response(code); self.send_header("Content-Type","application/json"); self.send_header("Cache-Control","no-store"); self.send_header("Content-Length",str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def do_GET(self):
        if self.path=="/live":
            self.sendj(200,{"status":"alive"}); return
        if self.path in ("/health","/ready"):
            self.sendj(200 if RESULT["status"]=="ok" else 503,{"status":RESULT["status"],"uptime_seconds":int(time.time()-STARTED_AT)}); return
        if self.path=="/status":
            token=os.getenv("PEFY_STATUS_TOKEN","")
            if not token or not hmac.compare_digest(self.headers.get("Authorization","").encode(),("Bearer "+token).encode()):
                self.sendj(403,{"error":"forbidden"}); return
            self.sendj(200,{"status":RESULT["status"],"graphify_verified":bool(RESULT["graphify"].get("execution_verified"))}); return
        if self.path=="/refresh":
            self.sendj(405,{"error":"remote_refresh_disabled"}); return
        self.sendj(404,{"error":"not_found"})
    def log_message(self,fmt,*args): print("health_http request completed",flush=True)

if __name__=="__main__":
    threading.Thread(target=run_checks,daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0",int(os.getenv("PORT","8080"))),H).serve_forever()

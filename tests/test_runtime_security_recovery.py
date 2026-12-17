import importlib.util
import os
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("runtime", Path(__file__).resolve().parents[1] / "pefy/runtime/graphify_health_server.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)

class RuntimeHTTP(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"PEFY_STATUS_TOKEN":"synthetic-test-token"})
        self.env.start()
        self.addCleanup(self.env.stop)
        runtime.RESULT.update(status="initializing", graphify={})
        self.server = runtime.ThreadingHTTPServer(("127.0.0.1",0), runtime.H)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 3)
        self.addCleanup(self.server.shutdown)
    def request(self,path,token=None):
        headers = {} if token is None else {"Authorization":"Bearer "+token}
        req = Request("http://127.0.0.1:"+str(self.server.server_port)+path,headers=headers)
        try:
            with urlopen(req,timeout=3) as response:
                return response.status, response.read()
        except HTTPError as e:
            with e:
                return e.code,e.read()
    def test_liveness(self):
        self.assertEqual(self.request("/live")[0],200)
    def test_readiness_fails_closed(self):
        self.assertEqual(self.request("/ready")[0],503)
    def test_anonymous_status(self):
        self.assertEqual(self.request("/status")[0],403)
    def test_wrong_token(self):
        self.assertEqual(self.request("/status","wrong")[0],403)
    def test_status_redaction(self):
        runtime.RESULT["graphify"]={"diagnostic_tail":"PRIVATE_MARKER","execution_verified":True}
        code, body = self.request("/status","synthetic-test-token")
        self.assertEqual(code,200)
        self.assertNotIn(b"PRIVATE_MARKER",body)
    def test_refresh_disabled(self):
        with patch.object(runtime,"run_checks") as run:
            self.assertEqual(self.request("/refresh")[0],405)
            run.assert_not_called()
    def test_missing_token_configuration(self):
        with patch.dict(os.environ,{"PEFY_STATUS_TOKEN":""}):
            self.assertEqual(self.request("/status","")[0],403)
    def test_ready_after_verified_state(self):
        runtime.RESULT.update(status="ok",graphify={"execution_verified":True})
        self.assertEqual(self.request("/ready")[0],200)

if __name__ == "__main__":
    unittest.main()

"""Exercise real lightweight children; no model loading or user data."""
import sys,json,socket,tempfile,threading,time,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
if '--worker' in sys.argv:
 import os
 class H(BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def do_GET(self):
   if self.path=='/slow':time.sleep(.6)
   body=json.dumps({'ok':True,'pid':os.getpid()}).encode();self.send_response(200);self.end_headers();self.wfile.write(body)
 ThreadingHTTPServer(('127.0.0.1',int(sys.argv[-1])),H).serve_forever()
 raise SystemExit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'voice'))
from service_gateway import Worker
class Lifecycle(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.cleanup_temp)
  with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
  self.worker=Worker([sys.executable,__file__,'--worker',str(port)],self.tmp.name,port,Path(self.tmp.name)/'log',.1,20)
  self.addCleanup(self.worker.close)
 def cleanup_temp(self):
  # Windows file/antivirus teardown can trail the last process exit briefly.
  for attempt in range(20):
   try:self.tmp.cleanup();return
   except PermissionError:
    if attempt==19:raise
    time.sleep(.1)
 def test_unload_reload_preserves_request_and_owns_process(self):
  self.assertIsNone(self.worker.process)
  status,_,body=self.worker.forward('/healthz',None,'application/json');self.assertEqual(status,200)
  old=self.worker.process;time.sleep(.15);self.assertTrue(self.worker.release_idle());self.assertIsNotNone(old.poll())
  _,_,again=self.worker.forward('/healthz',None,'application/json');self.assertNotEqual(json.loads(body)['pid'],json.loads(again)['pid'])
 def test_busy_child_cannot_be_evicted_and_concurrent_calls_share_child(self):
  self.worker.forward('/healthz',None,'application/json');child=self.worker.process;out=[]
  t=threading.Thread(target=lambda:out.append(self.worker.forward('/slow',None,'application/json')));t.start();time.sleep(.2)
  self.assertFalse(self.worker.release_idle());self.assertIsNone(child.poll());t.join()
  self.worker.forward('/healthz',None,'application/json');self.assertIs(self.worker.process,child)
 def test_unrelated_listener_is_not_adopted(self):
  with socket.socket() as listener:
   listener.bind(('127.0.0.1',self.worker.port));listener.listen()
   with self.assertRaisesRegex(RuntimeError,'端口'):self.worker.forward('/healthz',None,'application/json')
  self.assertIsNone(self.worker.process)
if __name__=='__main__':unittest.main()

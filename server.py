from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import json, sqlite3, re, os, secrets, time, hashlib
from urllib.parse import urlparse,parse_qs
ROOT=Path(__file__).parent
DB=os.environ.get('PIXEL_DB',str(ROOT/'town.db'))
ROOM=os.environ.get("PIXEL_ROOM", "")
ADMIN=os.environ.get("PIXEL_ADMIN", "")
def allowed(room): return not ROOM or secrets.compare_digest(room,ROOM)
def db():
 c=sqlite3.connect(DB,timeout=10); c.execute('PRAGMA busy_timeout=10000'); return c
with db() as c:
 c.execute('PRAGMA journal_mode=WAL'); c.execute('CREATE TABLE IF NOT EXISTS art(room TEXT,id TEXT PRIMARY KEY,owner TEXT,data TEXT)'); c.execute('CREATE TABLE IF NOT EXISTS presence(room TEXT,owner TEXT,seen REAL,PRIMARY KEY(room,owner))')
with db() as c:
 c.execute('CREATE TABLE IF NOT EXISTS movement(room TEXT,id TEXT PRIMARY KEY,x REAL,y REAL,seen REAL)')
class H(BaseHTTPRequestHandler):
 def send(self,data,status=200,typ='application/json'):
  b=json.dumps(data,ensure_ascii=False).encode() if typ=='application/json' else data; self.send_response(status); self.send_header('Content-Type',typ); self.send_header('Content-Length',str(len(b))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(b)
 def do_GET(self):
  u=urlparse(self.path)
  if u.path=='/health': return self.send({'ok':True})
  if u.path=='/': return self.send((ROOT/'index.html').read_bytes(),typ='text/html; charset=utf-8')
  if u.path!='/api/world': return self.send({'error':'not found'},404)
  q=parse_qs(u.query); room=q.get('room',[''])[0]; owner=q.get('owner',[''])[0]
  if not re.fullmatch(r'[A-Za-z0-9_-]{4,64}',room) or not re.fullmatch(r'[a-f0-9]{32}',owner): return self.send({'error':'invalid room or token'},400)
  if not allowed(room): return self.send({'error':'학급 코드가 올바르지 않습니다.'},403)
  with db() as c:
   c.execute('INSERT OR REPLACE INTO presence VALUES(?,?,?)',(room,owner,time.time())); c.execute('DELETE FROM presence WHERE seen<?',(time.time()-20,)); count=c.execute('SELECT count(*) FROM presence WHERE room=?',(room,)).fetchone()[0]; rows=c.execute('SELECT id,owner,data FROM art WHERE room=?',(room,)).fetchall()
  with db() as c:
   positions=c.execute('SELECT m.id,m.x,m.y FROM movement m JOIN art a ON a.id=m.id AND a.room=m.room WHERE m.room=?',(room,)).fetchall()
  rev=hashlib.sha256(''.join(sorted(i for i,o,d in rows)).encode()).hexdigest(); result={'online':count,'rev':rev,'positions':{i:[x,y] for i,x,y in positions}};
  if q.get('rev',[''])[0]!=rev: result['art']=[dict(json.loads(d),id=i,mine=o==owner) for i,o,d in rows]
  return self.send(result)
 def do_POST(self):
  if self.path not in ['/api/art','/api/admin/delete','/api/move']: return self.send({'error':'not found'},404)
  try:
   n=int(self.headers.get('Content-Length','0')); assert 0<n<400000; d=json.loads(self.rfile.read(n)); room=d['room']; owner=d['owner']; assert re.fullmatch(r'[A-Za-z0-9_-]{4,64}',room) and re.fullmatch(r'[a-f0-9]{32}',owner)
   if not allowed(room): return self.send({'error':'학급 코드가 올바르지 않습니다.'},403)
   with db() as c:
    if self.path=='/api/move':
     i=d['id']; x=d['x']; y=d['y']; assert isinstance(x,(int,float)) and isinstance(y,(int,float)) and 0<=x<=1 and 0<=y<=1
     row=c.execute('SELECT data FROM art WHERE room=? AND owner=? AND id=?',(room,owner,i)).fetchone()
     if not row or json.loads(row[0])['kind']!='character': return self.send({'error':'forbidden'},403)
     c.execute('INSERT OR REPLACE INTO movement VALUES(?,?,?,?,?)',(room,i,x,y,time.time())); c.commit(); return self.send({'ok':True})
    if self.path=='/api/admin/delete':
     if not ADMIN or not secrets.compare_digest(self.headers.get('X-Admin-Key',''),ADMIN): return self.send({'error':'forbidden'},403)
     c.execute('DELETE FROM art WHERE room=? AND id=?',(room,d['delete'])); return self.send({'ok':True})
    if d.get('delete'):
     c.execute('DELETE FROM art WHERE room=? AND owner=? AND id=?',(room,owner,d['delete'])); return self.send({'ok':True})
    a=d['art']; assert a['kind'] in ['character','object']; assert isinstance(a['name'],str) and 0<len(a['name'])<=24; assert a['size'] in [16,32,64]; assert 1<=len(a['frames'])<=4; assert all(len(f)==a['size']**2 and all(p=='' or re.fullmatch(r'#[a-fA-F0-9]{6}',p) for p in f) for f in a['frames']); assert a['motion'] in ['idle','hop','walk','fly','roll','dance','sway','blink']; assert a['behavior'] in ['wander','stay','manual']; assert 1<=a['speed']<=4; assert 1<=a['fps']<=12; assert 0<=a['x']<=1 and 0<=a['y']<=1; assert 1<=a['scale']<=3
    assert c.execute('SELECT count(*) FROM art WHERE room=?',(room,)).fetchone()[0]<300
    i=secrets.token_hex(12); c.execute('INSERT INTO art VALUES(?,?,?,?)',(room,i,owner,json.dumps(a,ensure_ascii=False))); c.commit(); return self.send({'ok':True,'id':i})
  except Exception: return self.send({'error':'등록할 수 없습니다. 입력값 또는 마을 작품 수를 확인하세요.'},400)
class Server(ThreadingHTTPServer):
 request_queue_size=128
if __name__=='__main__': Server(('0.0.0.0',int(os.environ.get('PORT',8000))),H).serve_forever()

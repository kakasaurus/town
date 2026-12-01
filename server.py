from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import json, sqlite3, re, os, secrets, time, hashlib, math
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
with db() as c:
 c.execute('CREATE TABLE IF NOT EXISTS greeting(room TEXT,id TEXT PRIMARY KEY,sender TEXT,target TEXT,seen REAL)')
 c.execute('CREATE INDEX IF NOT EXISTS greeting_room_seen ON greeting(room,seen)')
 c.execute('CREATE INDEX IF NOT EXISTS greeting_sender_seen ON greeting(room,sender,seen)')
def point(a,i,position,now):
 x=40+(position[0] if position else a['x'])*1840; y=50+(position[1] if position else a['y'])*1180
 if not position and a['kind']=='character' and a['behavior']=='wander':
  phase=now*a['speed']*.14+int(i[:6],16)%1000; x=max(20,min(1900,x+math.sin(phase)*54)); y=max(25,min(1250,y+math.cos(phase*.83)*38))
 return x,y
class H(BaseHTTPRequestHandler):
 def log_request(self,code='-',size='-'):
  self.log_message('%s %s %s',self.command,urlparse(self.path).path,code)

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
  with db() as c:
   recent=c.execute('SELECT g.id,g.sender,g.target,g.seen FROM greeting g JOIN art a ON a.id=g.sender AND a.room=g.room JOIN art b ON b.id=g.target AND b.room=g.room WHERE g.room=? AND g.seen>? ORDER BY g.seen DESC LIMIT 150',(room,time.time()-6)).fetchall()
  rev=hashlib.sha256(''.join(sorted(i for i,o,d in rows)).encode()).hexdigest(); result={'online':count,'rev':rev,'positions':{i:[x,y] for i,x,y in positions}};
  result['greetings']=[{'id':i,'from':a,'to':b,'seen':t} for i,a,b,t in recent]
  if q.get('rev',[''])[0]!=rev: result['art']=[dict(json.loads(d),id=i,mine=o==owner) for i,o,d in rows]
  return self.send(result)
 def do_POST(self):
  if self.path not in ['/api/art','/api/admin/delete','/api/move','/api/greet']: return self.send({'error':'not found'},404)
  try:
   n=int(self.headers.get('Content-Length','0')); assert 0<n<400000; d=json.loads(self.rfile.read(n)); room=d['room']; owner=d['owner']; assert re.fullmatch(r'[A-Za-z0-9_-]{4,64}',room) and re.fullmatch(r'[a-f0-9]{32}',owner)
   if not allowed(room): return self.send({'error':'학급 코드가 올바르지 않습니다.'},403)
   with db() as c:
    if self.path=='/api/greet':
     i=d['id']; target=d['target']; assert isinstance(i,str) and isinstance(target,str) and i!=target
     c.execute('BEGIN IMMEDIATE')
     now=time.time(); rows=c.execute('SELECT id,owner,data FROM art WHERE room=? AND id IN (?,?)',(room,i,target)).fetchall(); lookup={rid:(o,json.loads(data)) for rid,o,data in rows}
     if i not in lookup or target not in lookup or lookup[i][0]!=owner or lookup[target][0]==owner or any(a['kind']!='character' for o,a in lookup.values()): return self.send({'error':'forbidden'},403)
     positions={rid:(x,y) for rid,x,y in c.execute('SELECT id,x,y FROM movement WHERE room=? AND id IN (?,?)',(room,i,target))}
     a=point(lookup[i][1],i,positions.get(i),now); b=point(lookup[target][1],target,positions.get(target),now)
     if math.dist(a,b)>120: return self.send({'error':'too far'},409)
     if c.execute('SELECT 1 FROM greeting WHERE room=? AND sender=? AND seen>?',(room,i,now-1.8)).fetchone(): return self.send({'error':'slow down'},429)
     c.execute('DELETE FROM greeting WHERE seen<?',(now-30,)); gid=secrets.token_hex(12); c.execute('INSERT INTO greeting VALUES(?,?,?,?,?)',(room,gid,i,target,now)); c.commit(); return self.send({'ok':True,'greeting':{'id':gid,'from':i,'to':target,'seen':now}})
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

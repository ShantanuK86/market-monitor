import argparse, hashlib, json, os, re, sqlite3, time, logging
from pathlib import Path
from urllib.parse import urlsplit, urljoin, urlunsplit
from urllib.robotparser import RobotFileParser
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
import requests
from bs4 import BeautifulSoup

UA='SamsungMarketMonitor/2.0'
INTERVAL=900
BASE=Path(__file__).resolve().parent
SERVICE=re.compile(r'gaming\s*hub|smart\s*hub|tv\s*plus|smartthings|tizen|xbox|geforce|netflix|prime video|youtube|게이밍\s*허브|스마트\s*허브|삼성\s*tv|삼성\s*티비|samsung.{0,20}(tv|fernseher|téléviseur|televisor|televisie|televizyon)|telewizor.{0,15}samsung|televisão.{0,15}samsung|ทีวี.{0,15}samsung|سامسونج.{0,15}تلفزيون',re.I)
ISSUE=re.compile(r'outage|not working|not available|disappear|missing|unable|cannot|error|fail|won.t|crash|black screen|down\b|problem|오류|먹통|사라|안\s*됨|안\s*돼|장애|접속|fehler|störung|funktioniert nicht|verschwunden|panne|ne fonctionne|disparu|problème|no funciona|desapare|problema|non funziona|não funciona|falha|werkt niet|storing|verdwenen|fout|nie działa|nie dziala|błąd|awaria|çalışmıyor|hata|arıza|tidak bisa|tidak berfungsi|gangguan|không hoạt động|không xem được|lỗi|エラー|見られない|接続できない|不具合|لا يعمل|مشكلة|خطأ|ไม่ทำงาน|มีปัญหา|fungerar inte|ur funktion',re.I)

def db(path):
 c=sqlite3.connect(path); c.row_factory=sqlite3.Row
 c.executescript('''PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS health(id TEXT PRIMARY KEY, checked REAL, status TEXT, detail TEXT, due REAL DEFAULT 0, etag TEXT, modified TEXT, failures INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS hosts(host TEXT PRIMARY KEY, due REAL, blocked INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS robots(host TEXT PRIMARY KEY, checked REAL, body TEXT); CREATE TABLE IF NOT EXISTS evidence(url TEXT PRIMARY KEY, source TEXT, market TEXT, publisher TEXT, title TEXT, body TEXT, published REAL, first_seen REAL, last_seen REAL, digest TEXT, candidate INTEGER, origin TEXT);'''); return c

def host(url): return urlsplit(url).hostname

def valid(url):
 u=urlsplit(url); return u.scheme=='https' and bool(u.hostname) and not u.username and not u.password

def canon(url):
 u=urlsplit(url); return urlunsplit((u.scheme,u.netloc,u.path,u.query,''))

def parse_date(value):
 if not value: return None
 try: return parsedate_to_datetime(value).timestamp()
 except (ValueError,TypeError,OverflowError):
  try:
   from datetime import datetime
   d=datetime.fromisoformat(value.replace('Z','+00:00')); return d.timestamp() if d.tzinfo else None
  except ValueError: return None

def extract(s, content):
 if s['kind']=='rss':
  root=ET.fromstring(content); nodes=root.findall('./channel/item') or root.findall('{*}entry')
  for n in nodes:
   def get(*tags):
    for tag in tags:
     x=n.find(tag)
     if x is not None: return x.text or x.get('href','')
    return ''
   yield dict(url=get('link','{*}link'),title=get('title','{*}title'),body=BeautifulSoup(get('description','{*}summary'),'html.parser').get_text(' ',strip=True),published=parse_date(get('pubDate','{*}published','{*}updated')),publisher=get('source') or host(s['url']))
 else:
  soup=BeautifulSoup(content,'html.parser'); found={}
  for a in soup.select(s['selector']):
   link=canon(urljoin(s['url'],a.get('href',''))); title=a.get_text(' ',strip=True)
   if not valid(link) or host(link)!=host(s['url']) or not re.search(s['link_pattern'],urlsplit(link).path) or len(title)<8 or title.casefold() in {'view post','voir la publication','ver publicación','visualizza post','beitrag ansehen','게시물 보기'}: continue
   if link not in found or len(title)>len(found[link]): found[link]=title
  for link,title in found.items(): yield dict(url=link,title=title,body='',published=None,publisher=host(link))

def ingest(c,s,item,origin='crawl'):
 url=canon(item['url']); title=item['title'].strip(); body=item.get('body','').strip(); now=time.time()
 if not valid(url) or not title: return
 text=title+' '+body; digest=hashlib.sha256(text.encode()).hexdigest(); candidate=bool(ISSUE.search(text) and (s.get('tv_specific') or SERVICE.search(text)))
 c.execute('''INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET last_seen=excluded.last_seen,title=excluded.title,body=excluded.body,digest=excluded.digest,candidate=excluded.candidate,published=COALESCE(excluded.published,evidence.published)''',(url,s['id'],s.get('market','unknown'),item.get('publisher') or host(url),title[:1000],body[:3000],item.get('published'),now,now,digest,int(candidate),origin))

def mark(c,s,status,detail,due,failures=0,headers=None):
 c.execute('''INSERT INTO health(id,checked,status,detail,due,failures) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET checked=excluded.checked,status=excluded.status,detail=excluded.detail,due=excluded.due,failures=excluded.failures''',(s['id'],time.time(),status,detail,due,failures))
 if headers is not None: c.execute('UPDATE health SET etag=?,modified=? WHERE id=?',(headers.get('ETag'),headers.get('Last-Modified'),s['id']))
 c.commit()

def budget(c,h,due,blocked=0):
 c.execute('INSERT INTO hosts VALUES(?,?,?) ON CONFLICT(host) DO UPDATE SET due=max(hosts.due,excluded.due),blocked=max(hosts.blocked,excluded.blocked)',(h,due,blocked)); c.commit()

def poll(c,session,s):
 if not s.get('enabled') or not s.get('approved'): return
 url=s['url']; h=host(url); now=time.time(); interval=max(INTERVAL,s.get('interval_seconds',900)); group=s.get('budget_group',h)
 if not valid(url): raise ValueError('HTTPS only')
 state=c.execute('SELECT * FROM health WHERE id=?',(s['id'],)).fetchone(); gate=c.execute('SELECT * FROM hosts WHERE host=?',(group,)).fetchone()
 if state and (state['due']>now or state['status']=='blocked'): return
 if gate and (gate['blocked'] or gate['due']>now): return
 robot=c.execute('SELECT * FROM robots WHERE host=?',(h,)).fetchone(); is_robot=not robot or now-robot['checked']>86400
 target=f'https://{urlsplit(url).netloc}/robots.txt' if is_robot else url
 delay=INTERVAL
 if not is_robot:
  rp=RobotFileParser(); rp.parse(robot['body'].splitlines())
  if not rp.can_fetch(UA,url): mark(c,s,'blocked','robots disallows source',now+86400); return
  rate=rp.request_rate(UA); delay=max(delay,rp.crawl_delay(UA) or 0,rate.seconds/rate.requests if rate and rate.requests else 0)
 budget(c,group,now+delay)
 headers={}
 if state and not is_robot:
  if state['etag']: headers['If-None-Match']=state['etag']
  if state['modified']: headers['If-Modified-Since']=state['modified']
 try:
  with session.get(target,headers=headers,timeout=(10,25),allow_redirects=False,stream=True) as r:
   code=r.status_code
   if code in (401,403,407,451):
    budget(c,group,now+86400,1); mark(c,s,'blocked',f'HTTP {code}',now+86400); return
   if code==429:
    retry=r.headers.get('Retry-After',''); wait=max(3600,int(retry) if retry.isdigit() else (parse_date(retry) or now)-now); budget(c,group,now+wait); mark(c,s,'rate_limited','HTTP 429',now+wait); return
   if code==304 and not is_robot: mark(c,s,'ok','HTTP 304; unchanged',now+interval); return
   if code!=200 and not (is_robot and code==404): raise RuntimeError(f'HTTP {code}; redirects require registry review')
   data=bytearray()
   for chunk in r.iter_content(65536):
    data.extend(chunk)
    if len(data)>5_000_000: raise RuntimeError('response exceeds 5 MB')
   if is_robot:
    body=data.decode('utf8','replace') if code==200 else ''
    if code==200 and ('<html' in body[:500].lower() or '<!doctype' in body[:500].lower()): raise RuntimeError('invalid robots response')
    c.execute('INSERT OR REPLACE INTO robots VALUES(?,?,?)',(h,now,body)); mark(c,s,'robots_checked','policy retrieved; content pending',now+delay); return
   if re.search(rb'verify you are human|<title>just a moment|cf-chl-',data[:20000],re.I):
    budget(c,group,now+86400,1); mark(c,s,'blocked','challenge detected',now+86400); return
   items=list(extract(s,bytes(data)))
   for item in items: ingest(c,s,item)
   if not items: mark(c,s,'empty','no items extracted; inspect markup/feed',now+interval); return
   mark(c,s,'ok',f'HTTP 200; {len(items)} extracted',now+interval,headers=r.headers)
 except Exception as e:
  n=(state['failures'] if state else 0)+1; wait=max(interval,min(86400,900*2**min(n,7))); budget(c,group,now+wait); mark(c,s,'error',str(e)[:300],now+wait,n)

def report(c,model_path,threshold=.76):
 now=time.time(); rows=[dict(x) for x in c.execute('SELECT * FROM evidence WHERE candidate=1 AND first_seen>? AND (published IS NULL OR published>?) ORDER BY first_seen DESC LIMIT 2000',(now-86400,now-86400))]
 if not rows: return {'clusters':[],'candidate_count':0,'note':'No observed candidates; not proof of service health'}
 from sentence_transformers import SentenceTransformer
 if not Path(model_path).is_dir(): raise RuntimeError('Local model directory required; no network model download')
 model=SentenceTransformer(str(Path(model_path).resolve()),local_files_only=True,device='cpu',trust_remote_code=False)
 vectors=model.encode([x['title']+' '+x['body'] for x in rows],normalize_embeddings=True,show_progress_bar=False)
 groups=[]
 for i,v in enumerate(vectors):
  matches=[(min(float(v@vectors[j]) for j in g),k) for k,g in enumerate(groups)]; best=max(matches,default=(-1,-1))
  if best[0]>=threshold: groups[best[1]].append(i)
  else: groups.append([i])
 out=[]
 for g in groups:
  unique={rows[i]['digest']:rows[i] for i in g}; evidence=list(unique.values()); publishers={x['publisher'] for x in evidence}; markets={x['market'] for x in evidence}; dated=[x for x in evidence if x['published'] is not None and x['origin']=='crawl'];
  out.append(dict(label=evidence[0]['title'],status='review_candidate' if len(dated)>=3 and len({x['publisher'] for x in dated})>=2 else 'watch',unique_texts=len(evidence),publishers=sorted(publishers),source_markets=sorted(markets),evidence=evidence))
 return {'candidate_count':len(rows),'threshold':threshold,'clusters':sorted(out,key=lambda x:-x['unique_texts']),'note':'Source markets are not confirmed user locations. Unknown publication dates and imported evidence do not trigger review_candidate.'}

def main():
 p=argparse.ArgumentParser(); p.add_argument('action',choices=['run','once','health','report','import']); p.add_argument('--config',default=str(BASE/'sources.json')); p.add_argument('--db',default=str(BASE/'monitor.db')); p.add_argument('--model',default=str(BASE/'models/multilingual')); p.add_argument('--file'); a=p.parse_args(); c=db(a.db)
 if a.action=='health': print(json.dumps([dict(x) for x in c.execute('SELECT * FROM health')],indent=2)); return
 if a.action=='report': print(json.dumps(report(c,a.model),ensure_ascii=False,indent=2)); return
 if a.action=='import':
  for x in json.loads(Path(a.file).read_text()): ingest(c,{'id':x['source'],'market':x.get('market','unknown')},dict(x,published=parse_date(x.get('published'))),'imported_unverified')
  c.commit(); return
 with requests.Session() as session:
  session.headers['User-Agent']=UA; session.trust_env=True
  while True:
   sources=json.loads(Path(a.config).read_text()); states={x['id']:x['checked'] for x in c.execute('SELECT id,checked FROM health')}
   for s in sorted(sources,key=lambda x:states.get(x['id'],0)): poll(c,session,s)
   if a.action=='once': return
   time.sleep(30)
if __name__=='__main__': main()

"""Ruan Mei lines and local synthesis for the pet; no reference-character audio."""
from pathlib import Path
import hashlib,json,sys,time,urllib.request
root=Path(__file__).resolve().parents[2];pet=root/'desktop-pet'
sys.path.insert(0,str(root/'voice'))
import tts_server
import argparse
parser=argparse.ArgumentParser(description='Synthesize current catalogs without restoring historical lines')
parser.add_argument('--only',choices=['all','daily','interaction'],default='all')
parser.add_argument('--force',action='store_true')
args=parser.parse_args()
catalog=json.loads((pet/'renderer/voice-catalog.json').read_text('utf8'))
interactions=json.loads((pet/'renderer/interaction-catalog.json').read_text('utf8'))
daily=[line for g in catalog['groups'] for line in g['lines']]
assert len(daily)==36 and len({x['id'] for x in daily})==36
assert len(interactions)==18 and len({x['id'] for x in interactions})==18
plans=[]
if args.only in ('all','daily'):plans.append(('voice',daily))
if args.only in ('all','interaction'):plans.append(('interaction-voice',interactions))
total=sum(len(items) for _,items in plans)
original=(root/'voice/voices.json').read_bytes()
sys.path.insert(0,str(root/'app'))
import desktop
desktop.ensure_services(7788,str(Path.home()/'Documents/rm-workspace'),with_voice=True)
for attempt in range(120):
    try:
        with urllib.request.urlopen('http://127.0.0.1:9881/healthz',timeout=3) as response:
            if json.load(response).get('ok'):break
    except Exception:pass
    if attempt%6==0:print('Waiting for MeiMei voice services',flush=True)
    time.sleep(5)
else:raise RuntimeError('Voice services did not become ready')
done=0
for folder,items in plans:
    directory=pet/'assets'/folder;audio_dir=directory/'audio-final';audio_dir.mkdir(parents=True,exist_ok=True)
    records=[]
    try:
        previous={r['id']:r for r in json.loads((directory/'final-audio-map.json').read_text('utf8'))['lines']}
    except (OSError,ValueError,KeyError):previous={}
    for item in items:
        path=audio_dir/(item['id']+'.wav')
        old=previous.get(item['id'],{})
        if args.force or not path.is_file() or old.get('text')!=item['text'] or hashlib.sha256(path.read_bytes()).hexdigest()!=old.get('currentSha256'):
            request=urllib.request.Request('http://127.0.0.1:9881/v1/audio/speech',data=json.dumps({'input':item['text'],'voice':'ruanmei','response_format':'wav'}).encode('utf8'),headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request,timeout=900) as response:audio=response.read()
            issue=tts_server.wav_quality_issue(audio,item['text']);assert not issue,(item['id'],issue)
            path.write_bytes(audio)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        records.append(dict(item,currentPath=f"audio-final/{item['id']}.wav",currentSha256=digest))
        done+=1;print(f'{done}/{total} {folder}/{item["id"]}',flush=True)
        (root/'work/pet-voice-progress.json').write_text(json.dumps({'done':done,'total':total,'last':item['id']}),encoding='utf8')
    (directory/'final-audio-map.json').write_text(json.dumps({'status':'generated','generatedBy':'meimei-local-tts','generatedCount':len(items),'lines':records},ensure_ascii=False,indent=2),encoding='utf8')
assert (root/'voice/voices.json').read_bytes()==original
print(f'{total} clips ready; catalogs and Chinese voice config unchanged',flush=True)

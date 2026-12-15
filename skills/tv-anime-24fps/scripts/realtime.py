"""Build an offline, normal-speed human review page for short 24 fps MP4s."""
import argparse
import base64
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


def check_timeline(movie):
    """Do not present a timecode as a 24p frame number on a different timeline."""
    if not shutil.which('ffprobe'):
        return None
    raw = subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
        'stream=avg_frame_rate,time_base,duration_ts:frame=pts', '-of', 'json',
        str(movie.resolve())])
    info = json.loads(raw)
    stream, = info['streams']
    tb = Fraction(stream['time_base'])
    frames = info['frames']
    if (not frames or stream['avg_frame_rate'] != '24/1'
            or tb*stream['duration_ts'] != Fraction(len(frames), 24)
            or any(tb*f['pts'] != Fraction(i, 24) for i, f in enumerate(frames))):
        raise ValueError('a constant 24 fps track starting at time zero is required')
    return len(frames)

PAGE = """<!doctype html><html lang="ja"><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>24 fps ｜ 等速試写</title>
<style>
body{margin:16px auto;max-width:1100px;color:#eef1fa;background:#161824;font:16px system-ui;text-align:center}
video{display:block;margin:auto;max-width:100%;max-height:64vh}
button,textarea{border:0;border-radius:6px;padding:10px;margin:4px;font:inherit}
button{background:#b7cfff;cursor:pointer}button:disabled{opacity:.5}
textarea{width:86%;display:block;margin:10px auto}#info{color:#b6c7ef}
#seek{width:min(94%,620px);accent-color:#b7cfff}
#location{font-variant-numeric:tabular-nums}
button:focus-visible,input:focus-visible{outline:3px solid #ffcf82}
</style>
<video playsinline preload=auto id=v src="data:video/mp4;base64,MEDIA"></video>
<small id=timing></small>
<p id=info>等速で通し再生します。気になる瞬間に映像をタップ、または空白キー。</p>
<button id=go disabled>先頭から再生 ×1</button><button id=mark disabled>ここを記録</button>
<button id=save disabled>記録を保存</button>
<div id=points></div>
<div id=inspect hidden>
 <button id=back>7コマ戻る</button><button id=prev>← 1コマ</button><button id=next>1コマ →</button>
 <output id=location></output><br>
 <input aria-label="表示コマ" type=range min=1 step=1 id=seek>
</div>
<textarea id=note aria-label="目視所見" placeholder="目視所見を入力。マークは反応時間を含みます。再試写の前に記録を保存してください。"></textarea>
<script>
const el=id=>document.getElementById(id), v=el('v'), go=el('go'), mark=el('mark'),
 info=el('info'), save=el('save'), points=el('points'), note=el('note');
const seek=el('seek'), panel=el('inspect'), where=el('location');
const checkedFrames=CHECKED_FRAMES;
el('timing').textContent=checkedFrames ? '24 fps ｜ '+checkedFrames+' コマ ｜ 映像時刻を確認済み' :
 '映像時刻は未確認です。固定24 fps、先頭0秒の映像に限りコマ番号が有効です。';
let run,t0,cb,base,peek;
function cancel(token){if(token!=null)v.cancelVideoFrameCallback(token)}
const drops=()=>v.getVideoPlaybackQuality?.().droppedVideoFrames ?? null;
function ready(){if(!run)go.disabled=false}
v.onloadeddata=ready;if(v.readyState>=2)ready();
function fail(){info.textContent='再生できません。MP4対応ブラウザーで開いてください。';
 cancel(cb);cancel(peek);go.disabled=false;mark.disabled=true}
v.onerror=fail;
function frame(now,m){
 run.frames.push([m.mediaTime,m.presentedFrames,now-t0]);
 cb=v.requestVideoFrameCallback(frame)
}
go.onclick=async()=>{
 cancel(peek);panel.hidden=true;
 go.disabled=save.disabled=true; points.replaceChildren();note.value='';
 run={sha256:'HASH',rate:1,duration:v.duration,checkedFrames,marks:[],frames:[],events:[],
      inspections:[],callback:!!v.requestVideoFrameCallback,hidden:document.hidden};
 v.playbackRate=1;v.currentTime=0;
 base=drops();t0=performance.now();
 if(run.callback)cb=v.requestVideoFrameCallback(frame);
 info.textContent='等速再生中';
 try{await v.play();mark.disabled=false}catch(e){fail()}
};
document.onvisibilitychange=()=>{if(go.disabled&&run&&document.hidden)run.hidden=true};
for(const type of ['waiting','stalled','ratechange'])v.addEventListener(type,()=>{
 if(run&&go.disabled)run.events.push([type,v.currentTime,v.playbackRate])
});
mark.onclick=v.onclick=()=>{if(!mark.disabled){run.marks.push(v.currentTime);
 info.textContent='記録 '+run.marks.length+' 件 ｜ 再生中'}};
function position(frame){
 if(panel.hidden)return;
 cancel(peek);v.pause();
 seek.value=frame;
 const n=Number(seek.value);
 const item={target:n,mediaTime:null,observed:null};
 run.inspections.push(item);
 const message=n+' / '+seek.max+' コマ';
 where.textContent=message+'（指定）';
 if(run.callback)peek=v.requestVideoFrameCallback((time,m)=>{
  item.mediaTime=m.mediaTime;
  item.observed=1+Math.round(m.mediaTime*24);
  where.textContent=message+' ｜ '+m.mediaTime.toFixed(4)+' 秒'+
    (item.observed===n?'':' ｜ 通知は '+item.observed+' コマ目')
 });
 // Seek to the middle of the exposure, avoiding an exact boundary.
 v.currentTime=(n-.5)/24
}
seek.oninput=()=>position(seek.value);
el('back').onclick=()=>position(Number(seek.value)-7);
el('prev').onclick=()=>position(Number(seek.value)-1);
el('next').onclick=()=>position(Number(seek.value)+1);
document.onkeydown=e=>{
 if(e.target===note||e.altKey||e.ctrlKey||e.metaKey)return;
 if(!mark.disabled&&e.code==='Space'){e.preventDefault();if(!e.repeat)mark.click()}
 if(!panel.hidden&&['ArrowLeft','ArrowRight'].includes(e.key)){
  e.preventDefault();position(Number(seek.value)+(e.key==='ArrowLeft'?-1:1))
 }
};
v.onended=()=>{
 if(!go.disabled||!run)return;
 run.elapsedMs=performance.now()-t0;
 cancel(cb);
 run.dropped=base===null?null:drops()-base;
 go.disabled=save.disabled=false;mark.disabled=true;
 seek.max=checkedFrames??Math.max(1,Math.round(v.duration*24));seek.value=seek.max;
 where.textContent='全 '+seek.max+' コマ';panel.hidden=false;
 info.textContent='終了 '+(run.elapsedMs/1000).toFixed(3)+' 秒 ｜ 描画通知 '+(run.callback?run.frames.length:'不明')+
 ' ｜ ドロップ '+(run.dropped??'不明')+(run.hidden?' ｜ 非表示区間あり':'');
 for(const t of run.marks){
  const b=document.createElement('button');
  b.textContent=t.toFixed(3)+' 秒付近へ';
  b.onclick=()=>position(1+Math.floor(t*24));
  points.append(b)
 }
};
save.onclick=()=>{
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([JSON.stringify({...run,note:note.value},null,2)],{type:'application/json'}));
 a.download='review-'+run.sha256.slice(0,10)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
};
</script></html>"""


def build(movie, html):
    count = check_timeline(movie)
    data = movie.read_bytes()
    page = PAGE.replace('CHECKED_FRAMES', json.dumps(count)).replace(
        'HASH', hashlib.sha256(data).hexdigest()).replace(
        'MEDIA', base64.b64encode(data).decode('ascii'))
    with html.open('x', encoding='utf-8') as out:
        out.write(page)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('movie', type=Path)
    parser.add_argument('html', type=Path)
    args = parser.parse_args()
    try:
        build(args.movie, args.html)
    except (OSError, KeyError, TypeError, ValueError, ZeroDivisionError, subprocess.CalledProcessError) as err:
        parser.error(str(err))


if __name__ == '__main__':
    main()

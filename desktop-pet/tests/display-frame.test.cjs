'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {mixedScaling,pointInWindow,pointInWindowFrame,dragPoint}=require('../electron/display-frame.cjs');
const {createDesktopPointer}=require('../electron/desktop-pointer.cjs');
// A real desktop that showed the bug: 2560x1440 at 150% with 2560x1600 at 200% on its left.
const LEFT={id:2,scaleFactor:2,bounds:{x:-1280,y:0,width:1280,height:800},origin:{x:-2560,y:0}};
const MAIN={id:1,scaleFactor:1.5,bounds:{x:0,y:0,width:1707,height:960},origin:{x:0,y:0}};
const overlap=(a,b)=>Math.max(0,Math.min(a.x+a.width,b.x+b.width)-Math.max(a.x,b.x))*Math.max(0,Math.min(a.y+a.height,b.y+b.height)-Math.max(a.y,b.y));
function desktop(displays=[MAIN,LEFT]){
  const at=(d,p)=>({x:d.origin.x+(p.x-d.bounds.x)*d.scaleFactor,y:d.origin.y+(p.y-d.bounds.y)*d.scaleFactor});
  const nearest=p=>displays.find(({bounds:b})=>p.x>=b.x&&p.x<b.x+b.width&&p.y>=b.y&&p.y<b.y+b.height)
    ??displays.reduce((a,b)=>Math.abs(p.x-a.bounds.x-a.bounds.width/2)<=Math.abs(p.x-b.bounds.x-b.bounds.width/2)?a:b);
  const matching=b=>displays.reduce((a,d)=>overlap(b,d.bounds)>overlap(b,a.bounds)?d:a);
  return {getAllDisplays:()=>displays,getDisplayNearestPoint:nearest,getDisplayMatching:matching,
    dipToScreenPoint:p=>at(nearest(p),p),
    dipToScreenRect:(window,b)=>{const d=window?.display??matching(b),p=at(d,b);return {...p,width:b.width*d.scaleFactor,height:b.height*d.scaleFactor};},
    cursor:p=>{const d=displays.find(({origin:o,bounds:b,scaleFactor:k})=>p.x>=o.x&&p.x<o.x+b.width*k)??displays[0];
      return {x:d.bounds.x+(p.x-d.origin.x)/d.scaleFactor,y:d.bounds.y+(p.y-d.origin.y)/d.scaleFactor};}};
}
test('gaze stays level with a cursor on a monitor with different scaling',()=>{
  const screen=desktop(),content={x:-400,y:200,width:214,height:230},window={display:LEFT,getContentBounds:()=>content};
  // Physical pixels relative to the window, in its own 200% DIPs.
  for(const [x,y] of [[-900,500],[400,100],[400,500],[400,900],[400,1300],[2000,500]]){
    const {localX,localY}=pointInWindow(screen,window,screen.cursor({x,y}));
    assert.ok(Math.abs(localX-(x+800)/2)<1e-6&&Math.abs(localY-(y-400)/2)<1e-6,`${x},${y} -> ${localX},${localY}`);
  }
});
test('uniform scaling and hosts without the Windows conversion keep the plain subtraction',()=>{
  const plain=desktop([MAIN,{...LEFT,scaleFactor:1.5}]),window={getContentBounds:()=>({x:30,y:50,width:100,height:100})};
  plain.dipToScreenPoint=()=>assert.fail('no conversion is needed');
  assert.equal(mixedScaling(plain),false);assert.equal(mixedScaling({getAllDisplays:()=>[MAIN,LEFT]}),false);
  const {localX,localY}=pointInWindow(plain,window,{x:100,y:90});assert.deepEqual([localX,localY],[70,40]);
  const point={x:5,y:6};assert.equal(dragPoint(plain,point,{x:0,y:0,width:1,height:1},()=>MAIN),point);
});
test('dragging across a scaling seam keeps the grabbed point under the cursor both ways',()=>{
  const screen=desktop(),size={width:172,height:230};
  for(const [from,to] of [[-700,700],[700,-700]])for(const [fx,fy] of [[.5,.25],[.85,.5],[.1,.9]]){
    const home=from<0?LEFT:MAIN,start=screen.cursor({x:from,y:930});
    let cursor=start,bounds={...size,x:start.x-size.width*fx,y:start.y-size.height*fy};
    assert.equal(screen.getDisplayMatching(bounds).id,home.id);
    const pointer=createDesktopPointer({readCursor:()=>cursor,getBounds:()=>bounds,constrainBounds:b=>b,sendPointer(){},
      setPosition:(x,y)=>{bounds={...bounds,x,y};},locate:(p,b,grip)=>dragPoint(screen,p,b,screen.getDisplayMatching,grip)});
    pointer.startDrag();let switches=0,shown=home.id;
    for(let x=from;from<to?x<=to:x>=to;x+=Math.sign(to-from)*7){
      cursor=screen.cursor({x,y:930});pointer.sample();
      const display=screen.getDisplayMatching(bounds),rect=screen.dipToScreenRect(null,bounds);
      const dx=rect.x+rect.width*fx-x,dy=rect.y+rect.height*fy-930;
      // Only the size change itself may show, and only sideways at the seam.
      const resize=Math.abs(fx-.5)*size.width*(LEFT.scaleFactor-MAIN.scaleFactor)+8;
      assert.ok(Math.abs(dy)<1&&Math.abs(dx)<(Math.abs(x)<200?resize:1),`grip drifted ${dx},${dy} at ${x}`);
      if(display.id!==shown){switches++;shown=display.id;}
      pointer.sample();assert.equal(screen.getDisplayMatching(bounds).id,shown,'a still cursor cannot flip monitors');
    }
    pointer.endDrag();assert.equal(switches,1);
  }
});
test('a window spanning both monitors uses the scaling Windows gave it, not the larger DIP share',()=>{
  const screen=desktop(),span={x:-1280,y:0,width:2560,height:800};
  for(const display of [LEFT,MAIN]){
    const window={display,getContentBounds:()=>span},from={x:-2160,y:400},to={x:-1860,y:220};
    const a=pointInWindowFrame(screen,window,screen.cursor(from)),b=pointInWindowFrame(screen,window,screen.cursor(to));
    assert.ok(Math.abs((b.x-a.x)*display.scaleFactor-300)<1e-6&&Math.abs((b.y-a.y)*display.scaleFactor+180)<1e-6);
  }
});
test('a press that starts on the other side of the seam does not move the pet',()=>{
  const screen=desktop();let bounds={x:-100,y:400,width:172,height:230};const moves=[];
  assert.equal(screen.getDisplayMatching(bounds).id,LEFT.id);
  // The held point lies on the main monitor while the pet is shown by the left one.
  const cursor=screen.cursor({x:60,y:950});
  const pointer=createDesktopPointer({readCursor:()=>cursor,getBounds:()=>bounds,constrainBounds:b=>b,sendPointer(){},
    setPosition:(x,y)=>{moves.push([x,y]);bounds={...bounds,x,y};},locate:(p,b,grip)=>dragPoint(screen,p,b,screen.getDisplayMatching,grip)});
  pointer.startDrag();pointer.sample();pointer.endDrag();
  assert.ok(moves.every(([x,y])=>Math.hypot(x+100,y-400)<1e-6),JSON.stringify(moves));
});

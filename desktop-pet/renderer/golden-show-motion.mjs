/** Seated performance reference: BV1de411i7ed, 106–111 seconds.
 * Screen-left is the character's right hand. Coordinates belong to this rig only.
 */
export const SHOW_PROFILE='golden-and-gears';
export const SHOW_MOUTH=Object.freeze([580,695]);
export const SHOW_CUP_GRIP=Object.freeze([-38,-3]);
export const SHOW_CUP_RIM=Object.freeze([0,-23]);
const clamp=v=>Math.max(0,Math.min(1,v));
const ease=v=>{v=clamp(v);return v*v*v*(v*(v*6-15)+10);};
const mix=(a,b,t)=>a+(b-a)*t;
const point=(a,b,t)=>a.map((v,i)=>mix(v,b[i],t));
export function showAttachment(p,v){const c=Math.cos(p.angle||0),s=Math.sin(p.angle||0);return[p.x+c*v[0]-s*v[1],p.y+s*v[0]+c*v[1]];}
const prop=(kind,p,opacity=1)=>({kind,x:p[0],y:p[1],angle:0,opacity,scale:1});
export function showRest(age=0,enabled=true){const a=enabled?Math.sin(age*.9)*1.2:0;return{showProfile:SHOW_PROFILE,left:[542,982+a],right:[603,982+a],leftKind:'relaxedL',rightKind:'relaxedR',prop:null,fork:null,bite:null,sip:0,mouthOpen:0,chew:0,phase:'seated-rest'};}
// Seconds in the seated coffee cycle; each lift and pause has zero end velocity.
export const COFFEE_KEYS=Object.freeze([[0,0],[.9,0],[4.3,1],[6.3,1],[7.6,.84],[8.1,.84],[9.6,1],[11.8,1],[15.5,0]]);
export function referenceSip(t){if(t<=0||t>=COFFEE_KEYS.at(-1)[0])return 0;for(let i=1;i<COFFEE_KEYS.length;i++){const[a,x]=COFFEE_KEYS[i-1],[b,y]=COFFEE_KEYS[i];if(t<=b)return mix(x,y,ease((t-a)/(b-a)));}return 0;}
export function showSettled(id,age=0,{idleActions=true}={}){
 const t=idleActions?Math.max(0,age)*.55:0,s=showRest(t,idleActions);
 if(id==='tea'){
  const phase=(idleActions?Math.max(0,age):0)%17;
  const lift=referenceSip(phase);
  s.prop=prop('cup',point([579,962],[580,718],lift));s.prop.angle=.09*lift;
  s.left=showAttachment(s.prop,SHOW_CUP_GRIP);s.leftKind='cup';
  s.right=showAttachment(s.prop,[3,27]);s.rightKind='support';s.sip=lift;
  const closedAt=(start,end)=>ease((phase-start)/.42)*(1-ease((phase-end)/.45));
  s.sipBlink=closedAt(4.3,5.85)+closedAt(9.6,11.35);
  s.phase=lift>.95?'sip':lift>.01?'raise-or-lower-cup':'hold-cup';
 }else if(id==='cake'){
  const c=t%10,lift=ease((c-2)/1.5)*(1-ease((c-4.5)/1.3));
  s.prop=prop('cake',[560,952]);s.left=[539,973];s.leftKind='support';
  const tip=point([570,925],SHOW_MOUTH,lift);tip[0]+=18*Math.sin(Math.PI*lift);s.fork=prop('fork',tip);s.fork.angle=mix(-2.18,-1.04,lift);
  s.right=showAttachment(s.fork,[0,65]);s.rightKind='forkGrip';
  s.forkLift=lift;
  const closing=ease((c-3.65)/.63);
  s.mouthOpen=.60*ease((c-2.85)/.64)*(1-closing);
  s.lipCover=ease((c-3.42)/.23)*(1-ease((c-4.53)/.37));
  if(c>2.3&&c<4.28)s.bite=prop('bite',tip,ease((c-2.3)/.2));
  s.phase=lift>.9?'bite':'hold-dessert';
  s.cakeAttention=ease((c-.3)/.7)*(1-ease((c-3)/.8));
 }
 return s;
}
function blend(a,b,u){const s={...b,left:point(a.left,b.left,u),right:point(a.right,b.right,u),sip:mix(a.sip||0,b.sip||0,u),sipBlink:mix(a.sipBlink||0,b.sipBlink||0,u),forkLift:mix(a.forkLift||0,b.forkLift||0,u),lipCover:mix(a.lipCover||0,b.lipCover||0,u),mouthOpen:mix(a.mouthOpen||0,b.mouthOpen||0,u),cakeAttention:mix(a.cakeAttention||0,b.cakeAttention||0,u)};
 for(const side of['left','right']){const ak=a[side+'Grips']||{[a[side+'Kind']]:1},bk=b[side+'Grips']||{[b[side+'Kind']]:1};s[side+'Grips']=Object.fromEntries([...new Set([...Object.keys(ak),...Object.keys(bk)])].map(k=>[k,mix(ak[k]||0,bk[k]||0,u)]));}
 return s;}
export function showEnter(id,age,from,settings={}){
 const end=showSettled(id,0,settings),u=ease(age/(id==='cake'?2.2:id==='tea'?1.4:.9)),s=blend(from,end,u);
 for(const n of['prop','fork','bite'])if(end[n])s[n]={...end[n],opacity:Math.max(0,(u-.7)/.3)};
 s.phase='enter-'+id;return s;
}
export function showExit(from,age){
 const u=ease(age/1.4),rest=showRest(0,false),s=blend(from,rest,u);
 for(const n of['prop','fork','bite'])if(from[n]){
  const owner=n==='prop'?'left':'right',p=from[n];s[n]={...p,x:p.x+s[owner][0]-from[owner][0],y:p.y+s[owner][1]-from[owner][1],opacity:p.opacity*(1-ease((age-.75)/.6))};
 }
 s.phase='return-to-lap';return s;
}

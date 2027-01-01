// Native cursor sampling keeps dragging independent of rendering and IPC queues.
'use strict';
const {freeBounds,pointerPayload}=require('./host-policy.cjs');
const POINTER_INTERVAL_MS=16,DRAG_INTERVAL_MS=4;
function createDesktopPointer({readCursor,getBounds,setPosition,sendPointer,onDragEnd=()=>{},onDragState=()=>{},now=Date.now,constrainBounds=freeBounds,locate=point=>point}){
  let drag=null,sequence=0,pending=null,lastSent=null;
  const valid=point=>point&&Number.isFinite(point.x)&&Number.isFinite(point.y);
  function move(point){
    if(!drag||!valid(point))return;
    const current=getBounds();
    // Monitors with different scaling have different DIP frames. The host maps
    // the cursor into the frame the pet is shown in, keeping the grip in place.
    const at=locate(point,current,drag.grip);
    const next=constrainBounds({...drag.bounds,x:at.x+drag.grip.x,y:at.y+drag.grip.y});
    if(next.x!==current.x||next.y!==current.y)setPosition(next.x,next.y);
  }
  function sample(point=readCursor()){
    if(!valid(point))return;
    move(point);
    const payload=pointerPayload(point,getBounds()),sampledAt=now();
    // At most one unacknowledged cursor event. A busy renderer never accumulates
    // a trail of obsolete positions; after its ACK the next sample is current.
    if(pending)return;
    if(lastSent&&Object.keys(payload).every(key=>payload[key]===lastSent[key])&&!pending)return;
    const id=++sequence;pending={id};lastSent=payload;
    sendPointer({...payload,sequence:id,sampledAt});
  }
  function cancelDrag(){if(drag){drag=null;onDragState(false);}}
  return {
    sample,
    startDrag(point=readCursor()){
      if(!valid(point)||drag)return;
      const bounds=getBounds(),at=locate(point,bounds,null);
      drag={bounds,grip:{x:bounds.x-at.x,y:bounds.y-at.y}};onDragState(true);
    },
    endDrag(point=readCursor()){if(!drag)return;move(point);drag=null;onDragState(false);onDragEnd();},
    cancelDrag,
    acknowledge(id){if(pending?.id===id)pending=null;},
    reset(){cancelDrag();pending=null;lastSent=null;},
    get dragging(){return drag!==null;},
  };
}
module.exports={createDesktopPointer,POINTER_INTERVAL_MS,DRAG_INTERVAL_MS};

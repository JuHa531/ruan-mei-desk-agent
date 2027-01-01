// Pointer arithmetic across monitors with different Windows scaling.
//
// Electron reports the cursor in the DIP frame of the monitor under the cursor
// and a window in the DIP frame of the monitor that shows the window. With mixed
// scaling (for example 150% beside 200%) those frames do not line up: the same
// physical height has two different y values, so subtracting them points the gaze
// the wrong way and makes a dragged pet jump away from the cursor at the seam.
// Only physical pixels are shared, so cross-monitor differences are taken there.
'use strict';

const finitePoint=point=>point&&Number.isFinite(point.x)&&Number.isFinite(point.y);
const sameDisplay=(a,b)=>a&&b&&a.id===b.id;

/** Uniform scaling keeps every frame aligned; those desktops need no conversion. */
function mixedScaling(screen) {
  if(typeof screen.dipToScreenPoint!=='function')return false;
  const factors=screen.getAllDisplays().map(display=>display.scaleFactor).filter(Number.isFinite);
  return factors.some(factor=>Math.abs(factor-factors[0])>.01);
}

/** The cursor as seen from a window, in that window's own DIPs (its CSS pixels). */
function pointInWindow(screen,window,point) {
  const content=window.getContentBounds();
  const plain={content,localX:point.x-content.x,localY:point.y-content.y};
  if(!mixedScaling(screen)||typeof screen.dipToScreenRect!=='function')return plain;
  const cursor=screen.dipToScreenPoint(point),frame=screen.dipToScreenRect(window,content);
  const ratio=frame.width/content.width;
  if(!finitePoint(cursor)||!finitePoint(frame)||!Number.isFinite(ratio)||ratio<=0)return plain;
  return {content,localX:(cursor.x-frame.x)/ratio,localY:(cursor.y-frame.y)/ratio};
}

/**
 * The same, as a desktop position in the window's frame. An oversized pet shows
 * through one window spanning several monitors; only that window knows which
 * scaling Windows gave it, whatever share of each monitor it covers.
 */
function pointInWindowFrame(screen,window,point) {
  const {content,localX,localY}=pointInWindow(screen,window,point);
  return {x:content.x+localX,y:content.y+localY};
}

/** Express the cursor in another monitor's DIP frame, extended past its edges. */
function pointInDisplay(screen,point,display) {
  const {x,y}=display.bounds,cursor=screen.dipToScreenPoint(point),origin=screen.dipToScreenPoint({x,y});
  return {x:x+(cursor.x-origin.x)/display.scaleFactor,y:y+(cursor.y-origin.y)/display.scaleFactor};
}

/**
 * Cursor position to use while dragging `bounds`. `displayOf` tells which monitor
 * the host will place given bounds on. `grip` is the held offset from cursor to
 * bounds; without it the current position is being captured at the press.
 */
function dragPoint(screen,point,bounds,displayOf,grip=null) {
  if(!finitePoint(point)||!mixedScaling(screen))return point;
  const current=displayOf(bounds),under=screen.getDisplayNearestPoint(point);
  const inFrame=display=>sameDisplay(display,under)?point:pointInDisplay(screen,point,display);
  if(!grip)return current?inFrame(current):point;
  // Stay with the current monitor while that is self-consistent, then the one
  // under the cursor, so the pet cannot flicker between two frames at a seam.
  for(const display of [current,under,...screen.getAllDisplays()]){
    if(!display)continue;
    const at=inFrame(display);
    if(sameDisplay(displayOf({...bounds,x:at.x+grip.x,y:at.y+grip.y}),display))return at;
  }
  return current?holdAtSeam(bounds,inFrame(current),grip,box=>sameDisplay(displayOf(box),current)):point;
}

/**
 * The pet changes physical size between monitors, so a narrow band at the seam
 * belongs to neither frame. Rest against the seam there, following the cursor
 * along it, until the other monitor can take the pet with its grip intact.
 */
function holdAtSeam(bounds,at,grip,holds) {
  const wanted={x:at.x+grip.x,y:at.y+grip.y};
  for(const [across,along] of [['x','y'],['y','x']]){
    const box={...bounds,[along]:wanted[along]};
    if(!holds(box))continue;
    let inside=bounds[across],outside=wanted[across];
    while(Math.abs(outside-inside)>.5){
      const middle=(inside+outside)/2;
      if(holds({...box,[across]:middle}))inside=middle;else outside=middle;
    }
    return {[across]:inside-grip[across],[along]:at[along]};
  }
  return {x:bounds.x-grip.x,y:bounds.y-grip.y};
}

module.exports={mixedScaling,pointInWindow,pointInWindowFrame,pointInDisplay,dragPoint};

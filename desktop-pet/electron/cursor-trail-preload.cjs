'use strict';
const { contextBridge, ipcRenderer } = require('electron');
const subscribe = (channel, callback) => {
  if (typeof callback !== 'function') return () => {};
  const listener = (_event, value) => callback(value);
  ipcRenderer.on(channel, listener);
  return () => ipcRenderer.removeListener(channel, listener);
};
// This decoration cannot invoke host actions or input APIs. `frame` only tells the
// host that a display frame was painted; it carries no data.
contextBridge.exposeInMainWorld('ruanmeiCursorTrail', Object.freeze({
  onSample: callback => subscribe('cursor-trail:sample', callback),
  onClear: callback => subscribe('cursor-trail:clear', callback),
  onStyle: callback => subscribe('cursor-trail:style', callback),
  onDuration: callback => subscribe('cursor-trail:duration', callback),
  frame: () => ipcRenderer.send('cursor-trail:frame'),
}));

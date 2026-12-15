'use strict';
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('house', {
  start: () => ipcRenderer.send('start'),
  answer: (text) => ipcRenderer.send('answer', text),
  open: () => ipcRenderer.send('open'),
  where: () => ipcRenderer.invoke('where'),
  on: (fn) => ipcRenderer.on('house', (_e, ev) => fn(ev)),
});

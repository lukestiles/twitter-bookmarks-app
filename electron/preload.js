const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
  getAppPaths: () => ipcRenderer.invoke('get-app-paths'),
});

const { app, BrowserWindow, shell, ipcMain, dialog } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const net = require('net');

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------

const FLASK_PORT = 5151;
const FLASK_URL = `http://localhost:${FLASK_PORT}/`;
const APP_NAME = 'TwitterBookmarks';

// Paths inside the packaged app vs. development
const isDev = !app.isPackaged;
const projectRoot = isDev
  ? path.resolve(__dirname, '..')
  : path.resolve(process.resourcesPath, 'python-backend');

// User data directory (persists across updates)
const userDataDir = path.join(app.getPath('userData'));
const dataDir = path.join(userDataDir, 'data');
const browserDataDir = path.join(userDataDir, 'browser_data');

// ---------------------------------------------------------------------------
// Python subprocess management
// ---------------------------------------------------------------------------

let pythonProcess = null;
let mainWindow = null;

function findPython() {
  const fs = require('fs');
  // Prefer the project venv, then common system names
  const venvPython = path.join(projectRoot, '.venv', 'bin', 'python');
  if (fs.existsSync(venvPython)) return venvPython;

  const venvPython3 = path.join(projectRoot, '.venv', 'bin', 'python3');
  if (fs.existsSync(venvPython3)) return venvPython3;

  // Fall back to system Python
  return process.platform === 'win32' ? 'python' : 'python3';
}

function getPythonCommand() {
  if (isDev) {
    return {
      command: findPython(),
      args: [path.join(projectRoot, 'app.py')],
      cwd: projectRoot,
    };
  }
  // In production, use the PyInstaller bundle
  const exeName = process.platform === 'win32' ? 'app.exe' : 'app';
  return {
    command: path.join(projectRoot, exeName),
    args: [],
    cwd: projectRoot,
  };
}

function spawnPython() {
  const { command, args, cwd } = getPythonCommand();

  const env = {
    ...process.env,
    FLASK_PORT: String(FLASK_PORT),
    DATABASE_PATH: path.join(dataDir, 'bookmarks.db'),
    BROWSER_DATA_DIR: browserDataDir,
  };

  console.log(`[electron] Spawning Python: ${command} ${args.join(' ')}`);
  console.log(`[electron] Data dir: ${dataDir}`);

  pythonProcess = spawn(command, args, {
    cwd,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
    detached: process.platform !== 'win32',  // own process group on Unix
  });

  pythonProcess.stdout.on('data', (data) => {
    process.stdout.write(`[flask] ${data}`);
  });

  pythonProcess.stderr.on('data', (data) => {
    process.stderr.write(`[flask] ${data}`);
  });

  pythonProcess.on('error', (err) => {
    console.error('[electron] Failed to start Python process:', err.message);
  });

  pythonProcess.on('exit', (code, signal) => {
    console.log(`[electron] Python process exited: code=${code} signal=${signal}`);
    pythonProcess = null;
    // Show error dialog if the exit was unexpected (not triggered by app quit)
    if (code !== 0 && code !== null && !app.isQuitting) {
      dialog.showErrorBox(
        'Backend Error',
        `The Python backend crashed (exit code ${code}). The app will close.`
      );
      app.quit();
    }
  });
}

function killPython() {
  if (!pythonProcess) return;
  console.log('[electron] Killing Python process...');
  if (process.platform === 'win32') {
    // On Windows, spawn taskkill to ensure the process tree is killed
    spawn('taskkill', ['/pid', String(pythonProcess.pid), '/f', '/t']);
  } else {
    // Kill the entire process group (includes spawned Chromium etc.)
    try {
      process.kill(-pythonProcess.pid, 'SIGTERM');
    } catch (e) {
      // Fallback if process group kill fails
      try { pythonProcess.kill('SIGTERM'); } catch (_) {}
    }
  }
  pythonProcess = null;
}

// ---------------------------------------------------------------------------
// Wait for Flask to be ready
// ---------------------------------------------------------------------------

function waitForFlask(timeoutMs = 30000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    function tryConnect() {
      if (Date.now() - start > timeoutMs) {
        return reject(new Error('Timed out waiting for Flask to start'));
      }
      const socket = new net.Socket();
      socket.setTimeout(500);
      socket.once('connect', () => {
        socket.destroy();
        resolve();
      });
      socket.once('error', () => {
        socket.destroy();
        setTimeout(tryConnect, 200);
      });
      socket.once('timeout', () => {
        socket.destroy();
        setTimeout(tryConnect, 200);
      });
      socket.connect(FLASK_PORT, '127.0.0.1');
    }
    tryConnect();
  });
}

// ---------------------------------------------------------------------------
// BrowserWindow
// ---------------------------------------------------------------------------

function createWindow() {
  const windowOptions = {
    width: 1200,
    height: 800,
    minWidth: 800,
    minHeight: 600,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
    show: false,
  };

  // macOS-specific: hidden title bar with inset traffic lights
  if (process.platform === 'darwin') {
    windowOptions.titleBarStyle = 'hiddenInset';
  }

  mainWindow = new BrowserWindow(windowOptions);

  mainWindow.loadURL(FLASK_URL);

  // Show window once the page has loaded to avoid white flash
  mainWindow.once('ready-to-show', () => {
    mainWindow.show();
  });

  // Open external links (twitter.com, etc.) in the system browser
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isExternalURL(url)) {
      shell.openExternal(url);
      return { action: 'deny' };
    }
    return { action: 'allow' };
  });

  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (isExternalURL(url)) {
      event.preventDefault();
      shell.openExternal(url);
    }
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });

  // Open DevTools in development
  if (isDev && process.env.DEVTOOLS !== '0') {
    mainWindow.webContents.openDevTools({ mode: 'detach' });
  }
}

function isExternalURL(url) {
  try {
    const parsed = new URL(url);
    // Allow localhost (Flask) URLs, treat everything else as external
    return parsed.hostname !== 'localhost' && parsed.hostname !== '127.0.0.1';
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------
// IPC Handlers
// ---------------------------------------------------------------------------

ipcMain.handle('get-app-paths', () => ({
  userData: userDataDir,
  data: dataDir,
  browserData: browserDataDir,
}));

// ---------------------------------------------------------------------------
// App lifecycle
// ---------------------------------------------------------------------------

app.whenReady().then(async () => {
  // Ensure data directories exist
  const fs = require('fs');
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(browserDataDir, { recursive: true });

  // Start Flask backend
  spawnPython();

  try {
    console.log('[electron] Waiting for Flask...');
    await waitForFlask();
    console.log('[electron] Flask is ready!');
  } catch (err) {
    console.error('[electron]', err.message);
    app.quit();
    return;
  }

  createWindow();

  // macOS: re-create window when dock icon is clicked
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', () => {
  // On macOS, apps typically stay active until Cmd+Q
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.isQuitting = false;
app.on('before-quit', () => {
  app.isQuitting = true;
  killPython();
});

// Ensure cleanup on unexpected exit
process.on('exit', killPython);
process.on('SIGINT', () => { killPython(); process.exit(); });
process.on('SIGTERM', () => { killPython(); process.exit(); });

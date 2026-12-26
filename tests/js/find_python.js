'use strict';
const { execFileSync } = require('node:child_process');

/** Windows Store `python3` stub exits 9009; prefer `py -3` and real `python` installs. */
function findPython() {
  const tryRun = (exe, args) => {
    try {
      execFileSync(exe, args, { stdio: 'pipe' });
      return exe;
    } catch (e) {
      if (e.code === 'ENOENT' || e.status === 9009) return null;
      throw e;
    }
  };
  if (process.env.PYTHON) {
    const ok = tryRun(process.env.PYTHON, ['-c', 'import sys; assert sys.version_info[:2] >= (3, 10)']);
    if (ok) return ok;
  }
  if (process.platform === 'win32') {
    for (const args of [['-3', '-c', 'import sys'], ['-3.14', '-c', 'import sys'], ['-3.12', '-c', 'import sys']]) {
      const ok = tryRun('py', args);
      if (ok) return 'py';
    }
  }
  for (const exe of ['python', 'python3']) {
    const ok = tryRun(exe, ['-c', 'import sys; assert sys.version_info[:2] >= (3, 10)']);
    if (ok) return exe;
  }
  throw new Error('Need Python 3.10+ on PATH (on Windows use the python.org install or `py -3`, not the Store stub)');
}

function pythonArgs(exe, scriptArgs) {
  if (exe === 'py') return ['-3', ...scriptArgs];
  return scriptArgs;
}

module.exports = { findPython, pythonArgs };
#!/usr/bin/env node

const fs = require('fs');
const net = require('net');
const path = require('path');
const { spawn } = require('child_process');

const projectRoot = path.join(__dirname, '..');
const port = Number(process.env.PORT || 3000);
const shouldClean = process.argv.includes('--clean');

if (shouldClean) {
  fs.rmSync(path.join(projectRoot, '.next'), { recursive: true, force: true });
  console.log('Removed .next before starting the dev server.');
}

const probe = net.createServer();

probe.once('error', (error) => {
  if (error.code === 'EADDRINUSE') {
    console.error(
      `Port ${port} is already in use. Stop the existing dev server before starting another.`,
    );
    console.error(
      'Multiple Next.js dev servers sharing .next cause missing CSS/JS chunks. ' +
        'Stop the other server, then run this command again.',
    );
    process.exit(1);
  }

  throw error;
});

probe.once('listening', () => {
  probe.close(() => {
    const executable = path.join(
      projectRoot,
      'node_modules',
      '.bin',
      process.platform === 'win32' ? 'next.cmd' : 'next',
    );

    const child = spawn(executable, ['dev', '-p', String(port)], {
      cwd: projectRoot,
      env: process.env,
      shell: process.platform === 'win32',
      stdio: 'inherit',
    });

    child.on('exit', (code, signal) => {
      if (signal) {
        process.kill(process.pid, signal);
        return;
      }

      process.exit(code ?? 0);
    });
  });
});

probe.listen(port, '127.0.0.1');

'use strict';
/** Isolation self-report for GET /v1/control/info (read from /proc and /sys/fs/cgroup). */
const dns = require('node:dns');
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');

function read(file) {
  try {
    return fs.readFileSync(file, 'utf8').trim();
  } catch (_) {
    return null;
  }
}

function statusField(name) {
  const text = read('/proc/self/status') || '';
  const line = text.split('\n').find((l) => l.startsWith(`${name}:`));
  return line ? line.slice(name.length + 1).trim() : null;
}

function readOnlyRoot() {
  const probe = `/.nexaflow-write-probe-${process.pid}`;
  try {
    fs.writeFileSync(probe, 'x');
    fs.unlinkSync(probe);
    return false;
  } catch (_) {
    return true;
  }
}

function tcp(host, port, timeoutMs = 1500) {
  return new Promise((resolve) => {
    const socket = net.connect({ host, port });
    const done = (ok) => {
      socket.destroy();
      resolve(ok);
    };
    socket.setTimeout(timeoutMs, () => done(false));
    socket.once('connect', () => done(true));
    socket.once('error', () => done(false));
  });
}

function resolves(name, timeoutMs = 2000) {
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(false), timeoutMs);
    dns.lookup(name, (err) => {
      clearTimeout(timer);
      resolve(!err);
    });
  });
}

function ownSubnetGateway() {
  for (const list of Object.values(os.networkInterfaces())) {
    for (const addr of list || []) {
      if (addr.family === 'IPv4' && !addr.internal) {
        const parts = addr.address.split('.');
        return `${parts[0]}.${parts[1]}.${parts[2]}.1`;
      }
    }
  }
  return null;
}

async function hostReachable() {
  const gw = ownSubnetGateway();
  if (!gw) return false;
  const results = await Promise.all([22, 80, 8580, 8590].map((p) => tcp(gw, p, 1000)));
  return results.some(Boolean);
}

async function collect(workerName) {
  const [internet, metadata, host, dnsOk] = await Promise.all([
    tcp('1.1.1.1', 443),
    tcp('169.254.169.254', 80),
    hostReachable(),
    resolves('example.com'),
  ]);
  return {
    worker: workerName,
    runtime: `Node.js ${process.version}`,
    uid: process.getuid(),
    gid: process.getgid(),
    read_only_root: readOnlyRoot(),
    cap_eff: statusField('CapEff'),
    no_new_privs: statusField('NoNewPrivs') === '1',
    seccomp: statusField('Seccomp'),
    pids_max: read('/sys/fs/cgroup/pids.max'),
    memory_max: read('/sys/fs/cgroup/memory.max'),
    cpu_max: read('/sys/fs/cgroup/cpu.max'),
    docker_socket: fs.existsSync('/var/run/docker.sock'),
    internet_reachable: internet,
    metadata_reachable: metadata,
    host_reachable: host,
    external_dns: dnsOk,
  };
}

module.exports = { collect };

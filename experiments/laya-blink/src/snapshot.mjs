/** A repository exactly as of one commit: never the working tree. */
import { execFileSync } from 'node:child_process';
import { EXCLUDED_FILE_PATTERN } from './config.mjs';

const MAX_BUFFER = 512 * 1024 * 1024;

export function loadSnapshot(repoDir, sha) {
  const git = (args, input) =>
    execFileSync('git', ['-C', repoDir, ...args], { input, maxBuffer: MAX_BUFFER });

  const entries = git(['ls-tree', '-r', '-z', '--full-tree', sha])
    .toString('utf8')
    .split('\0')
    .filter(Boolean)
    .map((line) => {
      const [meta, path] = line.split('\t');
      const [mode, type, oid] = meta.split(' ');
      return { mode, type, oid, path };
    })
    // Symlinks and submodules hold no searchable content of their own.
    .filter((e) => e.type === 'blob' && e.mode !== '120000')
    .filter((e) => !EXCLUDED_FILE_PATTERN.test(e.path));

  const out = git(['cat-file', '--batch'], entries.map((e) => `${e.oid}\n`).join(''));
  const files = new Map();
  let offset = 0;
  for (const entry of entries) {
    const headerEnd = out.indexOf(10, offset);
    const size = Number(out.toString('utf8', offset, headerEnd).split(' ')[2]);
    const body = out.subarray(headerEnd + 1, headerEnd + 1 + size);
    offset = headerEnd + 1 + size + 1;
    if (!body.includes(0)) files.set(entry.path, body.toString('utf8'));
  }
  return { repoDir, sha, files, tree: buildTree([...files.keys()]) };
}

/** Directory nodes are { path, dirs: Map, files: [] }; the root path is ''. */
export function buildTree(paths) {
  const root = { path: '', dirs: new Map(), files: [] };
  for (const path of [...paths].sort()) {
    const parts = path.split('/');
    let node = root;
    for (const part of parts.slice(0, -1)) {
      if (!node.dirs.has(part)) {
        const childPath = node.path ? `${node.path}/${part}` : part;
        node.dirs.set(part, { path: childPath, dirs: new Map(), files: [] });
      }
      node = node.dirs.get(part);
    }
    node.files.push(path);
  }
  return root;
}

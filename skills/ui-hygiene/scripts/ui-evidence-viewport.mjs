#!/usr/bin/env node
// ui-evidence-viewport: find the UI evidence viewport the target repository
// declares in its own agent instructions, e.g. a line in AGENTS.md or CLAUDE.md:
//
//   UI evidence viewport: 1270×630 at scale 1.5
//
// The repository is the one at --repo (default: the current directory), never
// the directory this script is installed in. Starting at that directory and
// walking up to the git root, the nearest AGENTS.md / CLAUDE.md with a
// declaration wins (a symlinked CLAUDE.md -> AGENTS.md counts once). The scale
// is optional and defaults to 1.
//
//   node ui-evidence-viewport.mjs [--repo <dir>]
//
// Prints one JSON line: {"declared":true,"width":1270,"height":630,"scale":1.5,
// "source":"<file>:<line>"} or {"declared":false}. Always exits 0, so an
// undeclared repository falls back to the caller's own default.
// Also importable: resolveEvidenceViewport(dir).

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, realpathSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const DECLARATION =
  /^\s*(?:[-*+]\s+)?[*`]*UI evidence viewport[*`]*:[\s*`]*(\d+)\s*[×x]\s*(\d+)[\s`*]*(?:(?:at|@)\s*(?:scale\s*)?(\d+(?:\.\d+)?)\s*x?)?[\s`*.]*$/i;
const FILES = ["AGENTS.md", "CLAUDE.md"];

function gitRoot(dir) {
  try {
    return execFileSync("git", ["-C", dir, "rev-parse", "--show-toplevel"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return null;
  }
}

function declarationIn(file) {
  const lines = readFileSync(file, "utf8").split("\n");
  for (let i = 0; i < lines.length; i += 1) {
    const match = DECLARATION.exec(lines[i]);
    if (!match) continue;
    const width = Number(match[1]);
    const height = Number(match[2]);
    const scale = match[3] === undefined ? 1 : Number(match[3]);
    if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1 || !Number.isFinite(scale) || scale <= 0) {
      console.error(`ui-evidence-viewport: ignoring unusable declaration at ${file}:${i + 1}`);
      continue;
    }
    return { declared: true, width, height, scale, source: `${file}:${i + 1}` };
  }
  return null;
}

export function resolveEvidenceViewport(start = process.cwd()) {
  if (!existsSync(start)) return { declared: false };
  let dir = realpathSync(start);
  const root = gitRoot(dir) || dir;
  const seen = new Set();
  for (;;) {
    for (const name of FILES) {
      const file = path.join(dir, name);
      if (!existsSync(file)) continue;
      const real = realpathSync(file);
      if (seen.has(real)) continue;
      seen.add(real);
      const found = declarationIn(file);
      if (found) return found;
    }
    if (dir === root || path.dirname(dir) === dir) break;
    dir = path.dirname(dir);
  }
  return { declared: false };
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const at = process.argv.indexOf("--repo");
  console.log(JSON.stringify(resolveEvidenceViewport(at > 0 ? process.argv[at + 1] : process.cwd())));
}

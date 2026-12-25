/** Deterministic one-line summaries. No model writes them. */
import { SUMMARY_CHARS } from './config.mjs';

const clip = (text) => text.replace(/\s+/g, ' ').trim().slice(0, SUMMARY_CHARS);

function frontmatterDescription(content) {
  const block = content.match(/^---\r?\n([\s\S]*?)\r?\n---/)?.[1];
  const line = block?.match(/^description:\s*(.*)$/m)?.[1]?.trim();
  if (!line) return null;
  // Folded or literal YAML: the text starts on the following indented line.
  if (/^[>|][+-]?$/.test(line)) {
    return block.match(/^description:.*\r?\n\s+(.*)$/m)?.[1] ?? null;
  }
  return line.replace(/^["']|["']$/g, '');
}

export function summarizeFile(path, content) {
  const description = frontmatterDescription(content);
  if (description) return clip(description);
  const lines = content.split('\n');
  if (/\.mdx?$/i.test(path)) {
    const heading = lines.find((line) => /^#{1,3}\s+\S/.test(line));
    if (heading) return clip(heading.replace(/^#+\s+/, ''));
  }
  // First comment or docstring text near the top of the file.
  for (const line of lines.slice(0, 30)) {
    if (line.startsWith('#!')) continue;
    const comment = line.match(/^\s*(?:\/\*\*?|\/\/|#|\*(?!\/)|""")\s*(.*)$/)?.[1];
    const text = comment?.replace(/(\*\/|""")\s*$/, '').trim();
    if (text && text.length >= 10) return clip(text);
  }
  const first = lines.find(
    (line) => line.trim() && !/^\s*(#!|import\b|from\b|['"]use |[{}[\]<])/.test(line),
  );
  return first ? clip(first) : '';
}

/**
 * A directory is its SKILL.md or README.md line followed by its child names; the
 * line alone ("Hooks", "Archive") says too little. Tuned on the dev questions.
 */
export function summarizeDir(node, files, onRead = () => {}) {
  const names = [
    ...[...node.dirs.keys()].map((n) => `${n}/`),
    ...node.files.map((p) => p.split('/').at(-1)),
  ].join(', ');
  for (const name of ['SKILL.md', 'README.md']) {
    const path = node.path ? `${node.path}/${name}` : name;
    if (!files.has(path)) continue;
    onRead(path);
    const summary = summarizeFile(path, files.get(path));
    if (summary) return clip(`${summary}; ${names}`);
  }
  return clip(`contains: ${names}`);
}

/** Ranked-routing view of one directory's children. */
export function describeChildren(node, files, onRead = () => {}) {
  const dirs = [...node.dirs.entries()].map(([name, child]) => ({
    name: `${name}/`,
    path: child.path,
    dir: child,
    summary: summarizeDir(child, files, onRead),
  }));
  const leaves = node.files.map((path) => {
    onRead(path);
    return {
      name: path.split('/').at(-1),
      path,
      dir: null,
      summary: summarizeFile(path, files.get(path)),
    };
  });
  return [...dirs, ...leaves];
}

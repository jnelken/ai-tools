const FENCE = /```(?:javascript|js|mjs)?\s*([\s\S]*?)```/i;

function sliceBalancedFunction(source) {
  const start = source.search(/function\s+[A-Za-z_$]/);
  if (start < 0) return source.trim();
  const open = source.indexOf('{', start);
  if (open < 0) return source.slice(start).trim();

  let depth = 0;
  let quote = null;
  for (let i = open; i < source.length; i += 1) {
    const ch = source[i];
    const prev = source[i - 1];
    if (quote) {
      if (ch === quote && prev !== '\\') quote = null;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') {
      quote = ch;
      continue;
    }
    if (ch === '{') depth += 1;
    if (ch === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(start, i + 1).trim();
    }
  }
  return source.slice(start).trim();
}

export function extractCode(text) {
  const raw = String(text ?? '');
  const match = raw.match(FENCE);
  return sliceBalancedFunction(match ? match[1] : raw);
}

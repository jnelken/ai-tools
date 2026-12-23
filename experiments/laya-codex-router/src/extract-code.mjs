import vm from 'node:vm';

// A fence is a line of its own; backticks inside code are not delimiters.
const FENCE =
  /^[ \t]*```(?:javascript|js|mjs)?[ \t]*\r?\n([\s\S]*?)^[ \t]*```[ \t]*\r?$/im;

function compiles(source) {
  try {
    new vm.Script(source);
    return true;
  } catch {
    return false;
  }
}

/**
 * Keep a complete parseable function. Trailing status text is dropped only
 * when the full extract does not compile; V8 decides which braces belong to
 * comments, regexes, and template expressions.
 */
function sliceParseableFunction(source) {
  const trimmed = source.trim();
  if (compiles(trimmed)) return trimmed;

  const start = trimmed.search(/function\s+[A-Za-z_$]/);
  if (start < 0) return trimmed;
  const fromFn = trimmed.slice(start);
  if (compiles(fromFn)) return fromFn;

  for (let i = fromFn.length - 1; i >= 0; i -= 1) {
    if (fromFn[i] !== '}') continue;
    const candidate = fromFn.slice(0, i + 1).trim();
    if (compiles(candidate)) return candidate;
  }
  return fromFn.trim();
}

export function extractCode(text) {
  const raw = String(text ?? '');
  const match = raw.match(FENCE);
  // Source may quote a fence inside a comment or template literal. Then the whole
  // reply parses but the text before the fence is left unterminated. A Markdown
  // wrapper follows nothing, or prose that does not parse.
  if (match && compiles(raw) && !compiles(raw.slice(0, match.index))) {
    return raw.trim();
  }
  return sliceParseableFunction(match ? match[1] : raw);
}

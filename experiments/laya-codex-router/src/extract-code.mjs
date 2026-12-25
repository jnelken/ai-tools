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
 * ESM `export` / `export default` prefixes are not script syntax. Strip them
 * from top-level lines only when the source does not already compile.
 */
function stripTopLevelExportKeywords(source) {
  return source.replace(/^[ \t]*export(?:[ \t]+default)?[ \t]+/gm, '');
}

/** If `source` does not compile, strip top-level ESM `export` keywords. */
function stripExportsIfUncompilable(source) {
  return compiles(source) ? source : stripTopLevelExportKeywords(source);
}

/** The most leading lines of a reply that parse as JavaScript. */
function longestSource(text) {
  const lines = text.split('\n');
  for (let end = lines.length; end > 0; end -= 1) {
    const candidate = lines.slice(0, end).join('\n');
    if (compiles(candidate)) return candidate;
  }
  return '';
}

/**
 * Keep a complete parseable function. Trailing status text is dropped only
 * when the full extract does not compile; V8 decides which braces belong to
 * comments, regexes, and template expressions.
 */
function sliceParseableFunction(source) {
  let trimmed = stripExportsIfUncompilable(source.trim());
  if (compiles(trimmed)) return trimmed;

  // Keep top-level helpers: prefer the leading lines that parse and define or
  // export something. The scorer then checks for the requested export.
  const leading = longestSource(trimmed).trim();
  if (/\bfunction\s+[A-Za-z_$]|=>|\bexports\b/.test(leading)) return leading;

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
  // Trailing status lines are dropped before deciding.
  if (match && !compiles(raw.slice(0, match.index))) {
    const source = longestSource(stripExportsIfUncompilable(raw));
    if (source.length > match.index) return source.trim();
  }
  return sliceParseableFunction(match ? match[1] : raw);
}

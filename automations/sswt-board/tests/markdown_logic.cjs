// static/text.js: the markdown the pane renders from a session's reply, run in plain node with a fake h().
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SB = { h: (tag, attrs, ...kids) => ({ tag, attrs, kids: kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false) }) };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/text.js'), 'utf8'), { window: { SB }, URL });
// a compact string form: <tag>children</tag>, with a[href] for links
const show = n => typeof n === 'string' ? n : Array.isArray(n) ? n.map(show).join('')
  : n.tag === 'br' || n.tag === 'hr' ? `<${n.tag}>` : n.tag === 'a' ? `<a ${n.attrs.href}>${n.kids.map(show).join('')}</a>` : `<${n.tag}>${n.kids.map(show).join('')}</${n.tag}>`;
const inline = (t, linked) => show(SB.inline(t, linked));
const block = t => show(SB.markdown(t));

// inline: code, bold, italic, links (live only where asked), bare URLs, no emphasis inside words
assert.equal(inline('run `npm test` now'), 'run <code>npm test</code> now');
assert.equal(inline('**bold** and *it* and ~~gone~~'), '<strong>bold</strong> and <em>it</em> and <del>gone</del>');
assert.equal(inline('[woodrow #2165](https://github.com/x/pull/2165) merged', true), '<a https://github.com/x/pull/2165>woodrow #2165</a> merged');
assert.equal(inline('[woodrow #2165](https://github.com/x/pull/2165) merged', false), 'woodrow #2165 merged');
assert.equal(inline('[bad](javascript:alert)', true), 'bad');
assert.equal(inline('see https://example.com/a?b=1.', true), 'see <a https://example.com/a?b=1>https://example.com/a?b=1</a>.');
assert.equal(inline('snake_case and 2*3*4 stay', true), 'snake_case and 2*3*4 stay');
assert.equal(inline('[`code` label](https://a.dev/x)', true), '<a https://a.dev/x><code>code</code> label</a>');
// a pick option's text links too (the pane passes linked=true; the option is a div, not a button)
assert.equal(inline('Open [the preview](https://p.dev/x) or https://deploy-preview-2165.folio.concentro.io/a/b', true),
  'Open <a https://p.dev/x>the preview</a> or <a https://deploy-preview-2165.folio.concentro.io/a/b>https://deploy-preview-2165.folio.concentro.io/a/b</a>');
assert.equal(inline('``a ` b``'), '<code>a ` b</code>');

// blocks
assert.equal(block('One\ntwo'), '<p>One<br>two</p>');
assert.equal(block('All three are drafts:\n- [a #1](https://x.dev/1), merged\n- second'),
  '<p>All three are drafts:</p><ul><li><a https://x.dev/1>a #1</a>, merged</li><li>second</li></ul>');
assert.equal(block('1. one\n2. two\n   - nested\n3. three'), '<ol><li>one</li><li>two<ul><li>nested</li></ul></li><li>three</li></ol>');
assert.equal(block('- a\n\n- b'), '<ul><li>a</li><li>b</li></ul>');
assert.equal(block('- a\n  wrapped\n- b'), '<ul><li>a<br>wrapped</li><li>b</li></ul>');
assert.equal(block('```sh\nls -la\n  x\n```\nafter'), '<pre><code>ls -la\n  x</code></pre><p>after</p>');
assert.equal(block('# Title\ntext'), '<div>Title</div><p>text</p>');
assert.equal(block('> quoted\n> more'), '<blockquote><p>quoted<br>more</p></blockquote>');
assert.equal(block('---'), '<hr>');
assert.equal(block('| a | b |\n|---|:-:|\n| 1 | `2` |'),
  '<table><thead><tr><th>a</th><th>b</th></tr></thead><tbody><tr><td>1</td><td><code>2</code></td></tr></tbody></table>');
assert.equal(block('- one\n1. two'), '<ul><li>one</li></ul><ol><li>two</li></ol>');
assert.equal(block(''), '');
assert.equal(block('no <b>html</b> here'), '<p>no &lt;b&gt;html&lt;/b&gt; here</p>'.replace(/&lt;/g, '<').replace(/&gt;/g, '>'));
const links = SB.reloadLinks('bad token; reload the page');
assert.equal(links.length, 2);
assert.equal(links[0], 'bad token; ');
assert.equal(links[1].tag, 'a');
assert.equal(links[1].kids[0], 'reload the page');
assert.equal(JSON.stringify(SB.reloadLinks('plain failure')), '["plain failure"]');
console.log('PASS: markdown logic');

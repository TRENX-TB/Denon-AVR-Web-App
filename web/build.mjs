// Build: index.html (the readable source you edit) → dist/index.html (what the server hands out).
// Each inline <script> and <style> is minified with esbuild, markup comments are dropped (except <!--! … -->, the credits)
// and every run of whitespace holding a line break becomes one line break (attribute values are copied untouched).
// Top-level names are never renamed, so the onclick="…" handlers keep working.
// usage (from this folder): npm ci && npm run build
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { transformSync } from 'esbuild';

const html = readFileSync('index.html', 'utf8');
const version = JSON.parse(readFileSync('package.json', 'utf8')).version;
if (!html.includes(`<meta name="version" content="${version}">`)) throw new Error(`package.json says version ${version}, index.html doesn't`);
let out = '', i = 0;
const re = /<(script|style)(\s[^>]*)?>([\s\S]*?)<\/\1>/g;
for (let m; (m = re.exec(html)); ) {
  out += markup(html.slice(i, m.index));
  const [all, tag, attrs = '', body] = m;
  const opts = tag === 'script' ? { loader: 'js', target: 'es2020' } : { loader: 'css' };
  const code = transformSync(body, { ...opts, minify: true, legalComments: 'none' }).code.trim();
  out += `<${tag}${attrs}>${code}</${tag}>`;
  i = m.index + all.length;
}
out += markup(html.slice(i));
if (!out.endsWith('\n')) out += '\n';
mkdirSync('dist', { recursive: true });
writeFileSync('dist/index.html', out);
console.log(`${version}: index.html ${Buffer.byteLength(html)} B → dist/index.html ${Buffer.byteLength(out)} B`);

function markup(s) {
  let o = '', k = 0;
  while (k < s.length) {
    if (s.startsWith('<!--', k)) {
      const e = s.indexOf('-->', k), end = e < 0 ? s.length : e + 3;
      if (s.startsWith('<!--!', k)) o += s.slice(k, end);
      k = end; continue;
    }
    if (s[k] === '<') {             // a tag: copy it whole, minding quoted attribute values
      let q = null, j = k;
      for (; j < s.length; j++) { const c = s[j]; if (q) { if (c === q) q = null; } else if (c === '"' || c === "'") q = c; else if (c === '>') break; }
      o += s.slice(k, j + 1); k = j + 1; continue;
    }
    let j = s.indexOf('<', k); if (j < 0) j = s.length;
    o += s.slice(k, j).replace(/\s*\n\s*/g, '\n');
    k = j;
  }
  return o;
}

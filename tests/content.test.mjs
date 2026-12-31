import assert from 'node:assert';
import { readFileSync, existsSync, readdirSync } from 'node:fs';
import { createHash } from 'node:crypto';

const source = process.argv.includes('--source');
const sha = (p) => createHash('sha256').update(readFileSync(p)).digest('hex');

// Pinned legacy static assets: the refactor must not change a byte of
// them, and the Vite build must copy them verbatim into dist/.
const LEGACY = {
  'actions.css': 'ebc254713d852c523feb220f9de174ed705c9fdd3a5eb1ad72da7d57b9975de0',
  'ai-gateway.svg': 'c09346e2a2bf6b0d9dae528641341b43b87eac30cfe7042bb8f9aeba353e1c85',
  'app.js': '11a33ace74b21b6d46dcbe67bbb83c08a36545478d035a057ae75723407be7e0',
  'code_intel.css': 'c8b77824ec31ce0c1d175ee4f0f1c29e2c185d2f31d5e30c261140768b77f781',
  'commit_diff.css': 'f903c594988c155fd9b0d5e46deeb8408c262169cc1d02a09980a20c5e5df7c2',
  'commit_diff.js': 'd62ee9a293080d9721e8e16ba2ee354613f0a340b81ac41256519b261c360d39',
  'editor.css': '4b2dabbdae4c7ff9f0bf7b8a7e76bbc13f1377d31cf88231acd489c32d1e70f8',
  'editor.js': '167592d1959c8da2d3dd654fd67f5a964c578796b802087115753e47acf7f8be',
  'jobs.svg': '4a55bc96e1bc93dab93ce80b6db1c9e0c2e183d23aae7146ee93d8f7677cfe42',
  'repo.svg': '8f8250102c006688ba1afde224274f2870b9665799015a134c1a97ce94affd4d',
  'repo_switcher.css': 'eb8a4f9b58fd065dbe323351cf8e231a52689d9c33b66c52a1effafa88e53e87',
  'repo_switcher.js': 'ce58069557535956df86f2ff88fcb86327884321e1a6db5cd51bd3303de1d273',
  'sg_chat.css': 'a3656a79533e14191d70963ed947e2ded5bd46792780a3652aed2d080c2ba933',
  'sg_chat.js': '6d4da38cd1f12c99378c29738b3ae3eb9f46a419fb01b8652ad67ffd5a51fbfe',
  'spa.js': 'b16557e83f51dafa494b10338ee843d17bf8cb3547e4d12461cfa09057749bdd',
  'style.css': '8b1cbdda126edc51812c9df9905e090f0bace43c37347ffa0349bedb0a58062f',
};
assert.deepEqual(readdirSync('static').sort(), Object.keys(LEGACY).sort(), 'static/ file set changed');
for (const [name, hash] of Object.entries(LEGACY)) {
  assert.equal(sha(`static/${name}`), hash, `legacy static/${name} changed`);
}

// page_shell asset references unchanged, enhance.js added last (deferred).
const render = readFileSync('repo_explorer/render.py', 'utf8');
for (const ref of [
  '/static/style.css?v=20261229_header',
  '/static/pygments.css',
  '/static/repo_switcher.css?v=20261223_1',
  '/static/actions.css',
  '/static/commit_diff.css',
  '/static/code_intel.css?v=20261225_theme2',
  '/static/editor.css?v=20261225_ed2',
  '/static/sg_chat.css?v=20261225_ds5',
  '/static/app.js',
  '/static/spa.js?v=20261223_1',
  '/static/repo_switcher.js?v=20261223_1',
  '/static/editor.js?v=20261225_ed',
  '/static/sg_chat.js?v=20261225_ds6',
]) assert.ok(render.includes(ref), `page_shell ref missing: ${ref}`);
assert.ok(
  render.indexOf('/static/enhance.js') > render.indexOf('/static/sg_chat.js'),
  'enhance.js must load after existing scripts',
);

// Python serving: dist/<fn> preferred, static/<fn> fallback, pygments first.
const app = readFileSync('app.py', 'utf8');
assert.ok(app.indexOf('/static/pygments.css') < app.indexOf('path.startswith("/static/")'), 'pygments route must precede static');
assert.ok(app.includes('for fp in (DIST_DIR / fn, STATIC_DIR / fn):'), 'dist-then-static fallback missing');
assert.ok(readFileSync('repo_explorer/config.py', 'utf8').includes('DIST_DIR = BASE_DIR / "dist"'), 'DIST_DIR missing');

// React entry uses @firm/run-ui getTheme and renders nothing visible.
const enhance = readFileSync('src/enhance.tsx', 'utf8');
assert.ok(enhance.includes("import { getTheme } from '@firm/run-ui';"), 'getTheme import missing');
assert.ok(enhance.includes('return null;'), 'enhance must render null');
const pkg = JSON.parse(readFileSync('package.json', 'utf8'));
assert.equal(pkg.dependencies['@firm/run-ui'], 'git+https://github.com/itsr04nx/run-ui.git#926b472');
assert.ok(!existsSync('src/run-ui.ts'), 'local run-ui shim must stay deleted');
assert.ok(readFileSync('tsconfig.json', 'utf8').includes('./node_modules/@firm/run-ui/src/index.ts'), 'tsconfig alias must point at real run-ui src');
const vite = readFileSync('vite.config.ts', 'utf8');
assert.ok(vite.includes("publicDir: 'static'"), 'publicDir must copy legacy static verbatim');
assert.ok(vite.includes('./node_modules/@firm/run-ui/src/index.ts'), 'vite alias must point at real run-ui src');
assert.ok(vite.includes("fileName: () => 'enhance.js'"), 'enhance output name must be exact');

if (!source) {
  assert.ok(existsSync('dist/enhance.js'), 'dist/enhance.js missing');
  assert.deepEqual(
    readdirSync('dist').sort(),
    [...Object.keys(LEGACY), 'enhance.js'].sort(),
    'dist must contain exactly the legacy assets plus enhance.js',
  );
  for (const [name, hash] of Object.entries(LEGACY)) {
    assert.equal(sha(`dist/${name}`), hash, `dist/${name} is not a verbatim copy`);
  }
  const bundle = readFileSync('dist/enhance.js', 'utf8');
  for (const marker of ['rui_theme', 'rui-theme', 'data-theme', 'prefers-color-scheme: dark', 'repo-explorer-enhance']) {
    assert.ok(bundle.includes(marker), `enhance bundle missing getTheme marker: ${marker}`);
  }
}
console.log('repo-explorer content tests ok', source ? '(source)' : '(built)');

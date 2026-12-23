// Bundle only the two local entry points. A release runs without npm install.
import {build} from 'esbuild';
import {readFileSync, writeFileSync, readdirSync, mkdirSync} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const dir = dirname(fileURLToPath(import.meta.url));
const out = resolve(dir, '../../plugins/ae-ad-studio/creative/server');
const lock = JSON.parse(readFileSync(resolve(dir, 'package-lock.json'), 'utf8'));
const header = 'import {createRequire as _require} from "node:module"; const require = _require(import.meta.url);';
const bundle = await build({
  absWorkingDir: dir,
  entryPoints: { 'dist/studio': 'src/studio.ts', 'cli': 'cli.mjs' },
  outdir: out,
  write: false, bundle: true, metafile: true,
  platform: 'node', target: 'node22.13', format: 'esm',
  charset: 'utf8', legalComments: 'inline', banner: {js: header}
});
for (const file of bundle.outputFiles) {
  const dest = file.path.endsWith('cli.js') ? resolve(out, 'cli.mjs') : file.path;
  mkdirSync(dirname(dest), {recursive:true});
  writeFileSync(dest, file.contents);
}
const notices = ['Third-party notices for the local creative tools', ''];
for (const key of Object.keys(lock.packages).sort()) {
  if (!key || lock.packages[key].dev) continue;
  if (!Object.keys(bundle.metafile.inputs).some(path => path.startsWith(key + '/'))) continue;
  const folder = resolve(dir, key);
  const licenses = readdirSync(folder).filter(name => /^(license|notice|copyright)(\.|$)/i.test(name)).sort();
  if (!licenses.length) throw new Error('License not found in ' + key);
  notices.push(key.slice('node_modules/'.length) + ' ' + lock.packages[key].version);
  for (const file of licenses) notices.push(readFileSync(resolve(folder,file),'utf8').replaceAll('\r\n','\n').trim(), '');
}
writeFileSync(resolve(out,'THIRD_PARTY_NOTICES.txt'), notices.join('\n'));

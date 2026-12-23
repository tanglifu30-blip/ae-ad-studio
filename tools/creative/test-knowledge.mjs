// Build a test-only module in memory. Never write to the user's live sources.
import {build} from 'esbuild';
import {readFileSync,realpathSync,mkdtempSync,mkdirSync,writeFileSync,rmSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import assert from 'node:assert/strict';
const result=await build({entryPoints:[fileURLToPath(new URL('./src/knowledge.ts',import.meta.url))],bundle:true,platform:'node',format:'esm',write:false});
const {libraryAt,notesAt}=await import('data:text/javascript;base64,'+Buffer.from(result.outputFiles[0].contents).toString('base64'));
const base=fileURLToPath(new URL('../../plugins/ae-ad-studio/creative/knowledge/dist/patterns.bundle.json',import.meta.url));
const temp=mkdtempSync(join(realpathSync.native(tmpdir()),'creative-test-'));
try{
 const patterns=join(temp,'patterns'),notes=join(temp,'notes');
 const orig=JSON.parse(readFileSync(base,'utf8'));
 assert.equal(libraryAt(base,patterns).source,'bundle');
 mkdirSync(patterns);
 mkdirSync(notes);
 const more={...orig[0],id:'new-entry',name:'新知识测试条目'};
 writeFileSync(join(patterns,'new-entry.json'),JSON.stringify(more));
 writeFileSync(join(patterns,orig[0].id+'.json'),'{');
 const r=libraryAt(base,patterns);
 assert.equal(r.loaded,1);
 assert.equal(r.library.patterns.length,orig.length+1);
 assert.equal(r.library.byId('new-entry').name,more.name);
 assert.equal(r.library.byId(orig[0].id).name,orig[0].name);
 assert.deepEqual(r.skipped,[orig[0].id+'.json']);
 more.structure[0].end=0;
 writeFileSync(join(patterns,'new-entry.json'),JSON.stringify(more));
 assert.equal(libraryAt(base,patterns).library.patterns.length,orig.length);
 assert.equal(notesAt({limit:3,offset:0},notes).total,0);
 writeFileSync(join(notes,'新增.md'),'反差开篇');
 writeFileSync(join(notes,'skip.txt'),'反差开篇');
 assert.equal(notesAt({keyword:'反差',limit:3,offset:0},notes).total,1);
 console.log('PASS: fallback, overlay, bad JSON, time-range validation, dynamic notes');
} finally {rmSync(temp,{recursive:true,force:true})}

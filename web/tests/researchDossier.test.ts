import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import katex from 'katex';
import {physicsCode, codeTokens, denominatorTex} from '../src/physicsCode.ts';

const read=(path:string)=>readFileSync(new URL(path,import.meta.url),'utf8');
const data=JSON.parse(read('../public/notebooks/bbbar-v4.json'));
const manifest=JSON.parse(read('../../experiments/goal_5h_20261031/manifest.json'));
const source=JSON.parse(read('./fixtures/run_materials.json'));

test('every displayed graph maps to one actual source amplitude and complete particle assignment',()=>{
  assert.deepEqual(data.graphs.map((g:any)=>g.number),Array.from({length:219},(_,i)=>i+1));
  const counts:Record<string,number>={};
  for(const graph of data.graphs){
    assert.ok(source[data.graph_source].includes(graph.expression));
    assert.ok(graph.expression.includes(`Number == ${graph.number}]`));
    assert.equal(new Set(graph.edges.map((e:any)=>e.field)).size,graph.edges.length);
    assert.ok(graph.edges.every((e:any)=>e.particle && Number.isInteger(e.a) && Number.isInteger(e.b)));
    counts[graph.sector]=(counts[graph.sector]||0)+1;
  }
  assert.deepEqual(counts,{bottom_vertex:22,electron_vertex:9,boxes:9,neutral_selfenergy:123,tadpole:56});
});
test('all snippets are exact line slices of the executed snapshot, with registered full-file links',()=>{
  for(const s of data.snippets){
    assert.equal(s.code,source[s.path].split('\n').slice(s.first-1,s.last).join('\n'));
    assert.equal(manifest.artifacts.find((a:any)=>a.id===`code-${s.id}`).path,s.path);
    assert.ok(s.path.includes(`runs/${data.run_id}/code/`));
  }
});
test('actual plan, resume and human review meanings are preserved',()=>{
  assert.equal(data.tasks.length,15);assert.equal(data.phases.length,21);
  assert.equal(data.phases.filter((p:any)=>p.reused_verified_phase).length,4);
  assert.equal(data.tasks.find((t:any)=>t.task_id==='fresh_helicity').attempt,2);
  assert.equal(data.tasks.find((t:any)=>t.task_id==='ward_review').task_review.synthetic,true);
  assert.equal(data.scientific_acceptance,false);
});
test('every rendered formula parses as TeX, every literal evidence link is registered',()=>{
  const component=read('../src/RunDossier.tsx')+read('../src/PhysicsNotes.tsx')+read('../src/ResearchNotebook.tsx');
  const formulas=[...component.matchAll(/String\.raw`([^`]+)`/g)];
  assert.ok(formulas.length>=12);
  for(const match of formulas)assert.doesNotThrow(()=>katex.renderToString(match[1],{throwOnError:true}));
  const ids=new Set(manifest.artifacts.map((a:any)=>a.id));
  for(const match of component.matchAll(/onEvidence\('([^']+)'\)/g))assert.ok(ids.has(match[1]),match[1]);
});
test('displayed result remains the actual v4 result, not a replacement numerical fixture',()=>{
  const actual=JSON.parse(source[`runs/${data.run_id}/attempts/fresh_helicity/0002/report.json`]);
  for(const channel of ['QCD','EW'])assert.deepEqual(manifest.result_summary[channel].finite,actual.result_summary[channel].finite);
});


test('key Mathematica fragments preserve the executed source, including symbols and strings',()=>{
  for(const [id,fragment] of Object.entries(physicsCode)){
    const original=data.snippets.find((s:any)=>s.id===fragment.source);
    assert.ok(original, id);
    assert.ok(codeTokens(original.code).includes(codeTokens(fragment.code)), id);
  }
});
test('every actual graph denominator has a readable, valid mathematical representation',()=>{
  for(const graph of data.graphs)for(const d of graph.denominators){
    const tex=denominatorTex(d.momentum,d.mass);
    assert.ok(!tex.includes('FourMomentum'));
    assert.doesNotThrow(()=>katex.renderToString(tex,{throwOnError:true}),`graph ${graph.number}`);
  }
  assert.equal(denominatorTex('FourMomentum[Internal, 1] + FourMomentum[Outgoing, 1]','MB'),String.raw`\left(q + p_3\right)^2-m_b^2+i0`);
});

test('pole residuals and finite comparison errors are taken from the saved scientific report',()=>{
  const evidence=JSON.parse(read('../src/physicsEvidence.json'));
  const report=JSON.parse(source[evidence.source]);
  for(const power of ['-2','-1']){
    const checks=report.checks.filter((c:any)=>c.phase==='ew_finite'&&c.name.endsWith(`renormalized EW minus independent IR epsilon^${power}`));
    assert.equal(checks.length,16);
    assert.deepEqual(evidence.ir[power].checks,checks);
    const largest=checks.reduce((a:any,b:any)=>Number(a.scaled_error)>Number(b.scaled_error)?a:b);
    assert.equal(evidence.ir[power].max_scaled_error,largest.scaled_error);
    assert.ok(checks.every((c:any)=>c.passed&&c.threshold==='1e-20'));
  }
  assert.deepEqual(evidence.finite,report.checks.filter((c:any)=>c.name?.startsWith('Independent original full d-dimensional finite Born interference')));
  assert.equal(evidence.finite.length,2);
});
test('physics explanations link only to registered evidence, including expanded source fragments',()=>{
  const component=read('../src/PhysicsNotes.tsx');
  const ids=new Set(manifest.artifacts.map((a:any)=>a.id));
  for(const match of component.matchAll(/\[\s*'([^']+)'\s*,\s*'[^']+'\s*\]/g)){
    if(['ward','uv','ir'].includes(match[1]))continue;
    assert.ok(ids.has(match[1]),match[1]);
  }
  for(const fragment of Object.values(physicsCode))assert.ok(ids.has(`code-${fragment.source}`));
});

test('the new ABISS input explanation is backed by the native run and real shared source',()=>{
  const audit=JSON.parse(read('../src/abissAudit.json'));
  const record=JSON.parse(read('../../docs/workflow_audit_20261101/native_mass_contract.json'));
  const report=JSON.parse(read('../public/notebooks/abiss-mass-contract.json'));
  assert.deepEqual(report,JSON.parse(record['verified_shared_mass_contract/report.json']));
  assert.deepEqual(audit.checks,report.checks);
  assert.equal(report.passed,true);
  assert.equal(report.scientific_acceptance,false);
  assert.equal(report.checks.length,7);
  assert.ok(Object.values(record.unchanged_expressions).every(value=>value===true));
  assert.ok(codeTokens(read('../../fixtures/common/eeff_inputs.wl')).includes(codeTokens(audit.external_spinors.code)));
  const sources=JSON.parse(read('../../docs/workflow_audit_20261101/package_source_excerpts.json'));
  for(const entry of audit.native_sources)assert.ok(sources.some((s:any)=>s.path===entry.path&&s.excerpts.some((e:any)=>e.start===entry.first&&e.code===entry.code)));
});

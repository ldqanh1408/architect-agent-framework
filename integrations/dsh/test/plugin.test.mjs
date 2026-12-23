import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

import * as plugin from '../lib/index.js';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'));

test('the plugin has the module shape Cordis loads', () => {
	assert.equal(typeof plugin.name, 'string');
	assert.deepEqual(plugin.inject, ['tools', 'systemPrompt', 'agents', 'sessions']);
	assert.equal(typeof plugin.apply, 'function');
});

test('package.json is an ES module whose main is the checked-in lib and whose peers are pinned', () => {
	assert.equal(pkg.type, 'module');
	assert.equal(pkg.main, 'lib/index.js');
	assert.equal(pkg.peerDependencies['@deepseek-ai/cordis'], '~4.0.5');
	for (const [dep, range] of Object.entries(pkg.peerDependencies)) if (dep !== '@deepseek-ai/cordis') assert.equal(range, '0.2.1-rc.4', dep);
	assert.deepEqual(pkg.dsh, { bundle: { patch: './cordis.patch.yml' } });
});

test('apply needs a launcher and holds no workspace path', () => {
	assert.throws(() => plugin.apply(fakeCtx(), {}), /launcher/);
	assert.throws(() => plugin.apply(fakeCtx(), { launcher: [] }), /launcher/);
	assert.throws(() => plugin.apply(fakeCtx(), { launcher: ['a', 3] }), /launcher/);
	const dispose = plugin.apply(fakeCtx(), { launcher: ['architect-runtime'] });
	assert.equal(typeof dispose, 'function');
	dispose();
});

test('the bundle patch is one group with the plugin and a launcher without a folder', () => {
	const text = readFileSync(join(root, 'cordis.patch.yml'), 'utf8');
	assert.match(text, /name: cordis:group/);
	assert.match(text, /launcher:/);
	assert.doesNotMatch(text, /--workspace|[A-Za-z]:[\/]|\/Users\/|\/home\//);
});

// ---- P03-11: enforcement -------------------------------------------------------------------------------------------------------------------
const LAUNCH = { launcher: ['architect-runtime'] };

function fakeCtx() {
	const listeners = [];
	const guards = [];
	const sections = [];
	return {
		listeners,
		guards,
		sections,
		systemPrompt: {
			section(spec) {
				sections.push(spec);
				return () => sections.splice(sections.indexOf(spec), 1);
			},
		},
		on(event, fn) {
			const entry = { event, fn };
			listeners.push(entry);
			return () => listeners.splice(listeners.indexOf(entry), 1);
		},
		tools: {
			guard(fn) {
				guards.push(fn);
				return () => guards.splice(guards.indexOf(fn), 1);
			},
		},
	};
}

const rootAgent = { id: 'a-root', session: { header: { origin: 'user', delegationDepth: 0, sessionId: 's1', cwd: '/w' } } };
const helperAgent = { id: 'a-helper', session: { header: { origin: 'subagent', delegationDepth: 1, sessionId: 's2', cwd: '/w' } } };
const call = (name, agent = rootAgent, token = Symbol(name)) => ({ name, callId: `c-${name}`, token, arguments: { file_path: 'x' }, agent });

/** Runs the listener as DSH does, then the guard; returns the listener result ('next' when it let the call on) and the guard's refusal. */
async function run(ctx, exec) {
	let passed = false;
	const verdict = await ctx.listeners[0].fn(exec, async () => ((passed = true), 'next'));
	return { verdict, passed, guard: ctx.guards[0](exec) };
}

test('an allow goes on to the guard, which lets it through', async () => {
	const ctx = fakeCtx();
	plugin.apply(ctx, { ...LAUNCH, decide: async () => ({ decision: 'allow' }) });
	const r = await run(ctx, call('write'));
	assert.equal(r.verdict, 'next');
	assert.equal(r.guard, undefined);
});

test('a deny is returned with its policy and the guard never allows what the listener denied', async () => {
	const ctx = fakeCtx();
	plugin.apply(ctx, { ...LAUNCH, decide: async () => ({ decision: 'deny', reason: 'outside the job', policy_id: 'POL-X', decision_id: 'd1', recovery: 'ask first' }) });
	const exec = call('bash');
	const r = await run(ctx, exec);
	assert.deepEqual(r.verdict, { kind: 'deny', reason: 'outside the job', info: { policy_id: 'POL-X', decision_id: 'd1', recovery: 'ask first' } });
	assert.equal(r.passed, false);
	assert.equal(r.guard, 'outside the job');
});

test('a crashed or slow decision process denies, fail closed', async () => {
	for (const decide of [async () => { throw new Error('boom'); }, () => Promise.reject(new Error('the decision process did not answer within 4000 ms'))]) {
		const ctx = fakeCtx();
		plugin.apply(ctx, { ...LAUNCH, decide });
		const exec = call('write');
		const r = await run(ctx, exec);
		assert.equal(r.verdict.kind, 'deny');
		assert.equal(r.verdict.info.policy_id, 'POL-HOOK-UNJUDGEABLE');
		assert.match(r.guard, /missing/);
	}
});

test('a write-class call that never reached the listener is refused by the guard', () => {
	const ctx = fakeCtx();
	plugin.apply(ctx, { ...LAUNCH, decide: async () => ({ decision: 'allow' }) });
	assert.match(ctx.guards[0](call('edit')), /missing/);
	assert.match(ctx.guards[0](call('mcp__architect-runtime__architect_job_complete')), /missing/);
});

test('other tools are not judged and no decision process is started for them', async () => {
	const ctx = fakeCtx();
	let asked = 0;
	plugin.apply(ctx, { ...LAUNCH, decide: async () => (asked++, { decision: 'allow' }) });
	const r = await run(ctx, call('read'));
	assert.equal(r.verdict, 'next');
	assert.equal(r.guard, undefined);
	assert.equal(asked, 0);
});

test('the decision is found by token when the guard sees another object', async () => {
	const ctx = fakeCtx();
	plugin.apply(ctx, { ...LAUNCH, decide: async () => ({ decision: 'deny', reason: 'no' }) });
	const exec = call('write');
	await ctx.listeners[0].fn(exec, async () => 'next');
	assert.equal(ctx.guards[0]({ ...exec }), 'no');
});

test('the payload names the caller from the session header: a helper is a subagent, the root is not', async () => {
	const seen = [];
	const ctx = fakeCtx();
	plugin.apply(ctx, { ...LAUNCH, decide: async (p) => (seen.push(p), { decision: 'allow' }) });
	await run(ctx, call('write', rootAgent));
	await run(ctx, call('write', helperAgent));
	await run(ctx, call('write', undefined === 1 ? null : { id: 'bare' }));
	assert.deepEqual(seen[0].agent, { id: 'a-root', origin: 'user', delegationDepth: 0 });
	assert.deepEqual(seen[1].agent, { id: 'a-helper', origin: 'subagent', delegationDepth: 1 });
	assert.deepEqual(seen[2].agent, { id: 'bare', origin: null, delegationDepth: null });
	assert.equal(seen[1].sessionId, 's2');
	assert.equal(seen[1].cwd, '/w');
	assert.deepEqual(Object.keys(seen[0]).sort(), ['agent', 'arguments', 'callId', 'cwd', 'name', 'sessionId']);
});

test('the job hand-in through the MCP server is judged', async () => {
	const ctx = fakeCtx();
	plugin.apply(ctx, { ...LAUNCH, decide: async () => ({ decision: 'deny', reason: 'not yours' }) });
	const r = await run(ctx, call('mcp__architect-runtime__architect_job_complete', helperAgent));
	assert.equal(r.verdict.kind, 'deny');
});

test('the disposer removes the listener and the guard', () => {
	const ctx = fakeCtx();
	const dispose = plugin.apply(ctx, { ...LAUNCH, decide: async () => ({ decision: 'allow' }) });
	assert.equal(ctx.listeners.length + ctx.guards.length, 7);
	dispose();
	assert.equal(ctx.listeners.length + ctx.guards.length, 0);
});

test('runDecision starts the launcher with the hook arguments, sends the call on stdin and reads the decision', async () => {
	const script = "let s='';process.stdin.on('data',d=>s+=d).on('end',()=>{const p=JSON.parse(s);console.log(JSON.stringify({decision:process.argv.slice(1).join(' ')==='hook pre-tool-use --harness dsh'&&p.name==='write'?'allow':'deny'}))})";
	const doc = await plugin.runDecision([process.execPath, '-e', script, '--'], { name: 'write' }, 8000);
	assert.equal(doc.decision, 'allow');
	await assert.rejects(plugin.runDecision([process.execPath, '-e', 'setTimeout(()=>{},5000)', '--'], {}, 300), /did not answer/);
	await assert.rejects(plugin.runDecision([process.execPath, '-e', 'console.log("nope")', '--'], {}, 5000));
	await assert.rejects(plugin.runDecision(['no-such-launcher-xyz'], {}, 5000));
});

// ---- P03-12: the prompt section ------------------------------------------------------------------------------------------------------------
const created = (ctx, session = { header: { cwd: '/w', sessionId: 's1' } }) => ctx.listeners.find((l) => l.event === 'session/created').fn(session);
const settle = () => new Promise((resolve) => setImmediate(resolve));

test('the section holds the context text, refreshed on each session/created', async () => {
	const ctx = fakeCtx();
	let n = 0;
	const asked = [];
	plugin.apply(ctx, { ...LAUNCH, context: async (session) => (asked.push(session), `state ${++n}`) });
	await created(ctx);
	assert.deepEqual(ctx.sections.map((x) => [x.name, x.text]), [[plugin.SECTION_NAME, 'state 1']]);
	await created(ctx);
	assert.deepEqual(ctx.sections.map((x) => x.text), ['state 2']);
	assert.deepEqual(asked[0], { cwd: '/w', sessionId: 's1' });
});

test('an unavailable context leaves the section empty and logs the reason', async () => {
	const ctx = fakeCtx();
	const logged = [];
	let fail = false;
	plugin.apply(ctx, { ...LAUNCH, log: (m) => logged.push(m), context: async () => { if (fail) throw new Error('hook down'); return 'text'; } });
	await created(ctx);
	assert.equal(ctx.sections.length, 1);
	fail = true;
	await created(ctx);
	assert.equal(ctx.sections.length, 0);
	assert.match(logged[0], /hook down/);
});

test('a refresh that ends after the plugin was disposed adds nothing', async () => {
	const ctx = fakeCtx();
	let release;
	const dispose = plugin.apply(ctx, { ...LAUNCH, context: () => new Promise((resolve) => (release = () => resolve('late'))) });
	const pending = created(ctx);
	dispose();
	release();
	await pending;
	await settle();
	assert.equal(ctx.sections.length, 0);
});

test('runContext runs the session-start hook in the session folder and returns its text', async () => {
	const script = "let s='';process.stdin.on('data',d=>s+=d).on('end',()=>console.log(JSON.stringify({context:process.argv.slice(1).join(' ')+'|'+process.cwd()})))";
	const here = process.cwd();
	const text = await plugin.runContext([process.execPath, '-e', script, '--'], { cwd: here, sessionId: 's' }, 8000);
	assert.ok(text.startsWith('hook session-start --harness dsh|'));
	await assert.rejects(plugin.runContext([process.execPath, '-e', 'console.log("{}")', '--'], {}, 5000), /no text/);
});

// ---- P03-13: observe and dispose ------------------------------------------------------------------------------------------------------------
const fire = (ctx, event, arg) => ctx.listeners.filter((l) => l.event === event).forEach((l) => l.fn(arg));

test('the four events are sent to observe with the ids the journal needs and nothing is awaited', () => {
	const ctx = fakeCtx();
	const seen = [];
	plugin.apply(ctx, { ...LAUNCH, context: async () => 'x', observe: async (p) => seen.push(p) });
	const session = { header: { cwd: '/w', sessionId: 's9' } };
	fire(ctx, 'session/created', session);
	fire(ctx, 'session/disposed', session);
	fire(ctx, 'agent/created', helperAgent);
	fire(ctx, 'agent/disposed', helperAgent);
	assert.deepEqual(seen.map((p) => p.event), ['session/created', 'session/disposed', 'agent/created', 'agent/disposed']);
	assert.deepEqual(seen[0], { event: 'session/created', sessionId: 's9', cwd: '/w', agent: { id: null, origin: null, delegationDepth: null } });
	assert.deepEqual(seen[2], { event: 'agent/created', sessionId: 's2', cwd: '/w', agent: { id: 'a-helper', origin: 'subagent', delegationDepth: 1 } });
});

test('an observer that throws or rejects changes nothing', () => {
	const ctx = fakeCtx();
	plugin.apply(ctx, { ...LAUNCH, context: async () => 'x', observe: () => { throw new Error('no'); } });
	fire(ctx, 'agent/created', helperAgent);
	const ctx2 = fakeCtx();
	plugin.apply(ctx2, { ...LAUNCH, context: async () => 'x', observe: () => Promise.reject(new Error('no')) });
	fire(ctx2, 'agent/created', helperAgent);
});

test('after dispose no listener, guard or section is left and observation stops', async () => {
	const ctx = fakeCtx();
	const seen = [];
	const dispose = plugin.apply(ctx, { ...LAUNCH, context: async () => 'text', observe: async (p) => seen.push(p) });
	await created(ctx);
	assert.deepEqual([ctx.listeners.length > 0, ctx.guards.length, ctx.sections.length], [true, 1, 1]);
	fire(ctx, 'agent/created', helperAgent);
	assert.equal(seen.length, 1);
	dispose();
	assert.deepEqual([ctx.listeners.length, ctx.guards.length, ctx.sections.length], [0, 0, 0]);
	fire(ctx, 'agent/created', helperAgent);
	assert.equal(seen.length, 1, 'nothing observed after dispose');
});

test('dispose kills a pending child process', async () => {
	const ctx = fakeCtx();
	const children = new Set();
	const dispose = plugin.apply(ctx, { launcher: [process.execPath, '-e', 'setTimeout(()=>{},20000)', '--'], writeTools: ['write'], decisionTimeoutMs: 20000 });
	const pending = ctx.listeners[0].fn(call('write'), async () => 'next');
	await settle();
	await new Promise((resolve) => setTimeout(resolve, 150));
	dispose();
	const verdict = await pending;
	assert.equal(verdict.kind, 'deny');
	void children;
});

test('a root agent with no header id gives its own id as the session id (measured on DSH web: agent.id is the session id)', () => {
	const exec = { name: 'write', callId: 'c', token: 1, arguments: {}, agent: { id: 'session-abc', session: { header: { origin: 'user', delegationDepth: 0, cwd: '/w' } } } };
	assert.equal(plugin.payloadOf(exec).sessionId, 'session-abc');
});

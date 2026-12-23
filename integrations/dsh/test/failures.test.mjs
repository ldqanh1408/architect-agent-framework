import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';

import * as plugin from '../lib/index.js';

function fakeCtx() {
	const listeners = [];
	const guards = [];
	const sections = [];
	return {
		listeners,
		guards,
		sections,
		logger: { warn() {} },
		systemPrompt: {
			section(spec) {
				sections.push(spec);
				return () => {
					const idx = sections.indexOf(spec);
					if (idx >= 0) sections.splice(idx, 1);
				};
			},
		},
		on(event, fn) {
			const entry = { event, fn };
			listeners.push(entry);
			return () => {
				const idx = listeners.indexOf(entry);
				if (idx >= 0) listeners.splice(idx, 1);
			};
		},
		tools: {
			guard(fn) {
				guards.push(fn);
				return () => {
					const idx = guards.indexOf(fn);
					if (idx >= 0) guards.splice(idx, 1);
				};
			},
		},
	};
}

const rootAgent = { id: 'a-root', session: { header: { origin: 'user', delegationDepth: 0, sessionId: 's1', cwd: '/w' } } };
const call = (name, agent = rootAgent, token = Symbol(name)) => ({
	name,
	callId: `c-${name}`,
	token,
	arguments: { file_path: 'architecture/p.md' },
	agent,
});

async function runTool(ctx, exec, nextFn = async () => 'next') {
	const pre = ctx.listeners.find((l) => l.event === 'tools/pre-execute');
	assert.ok(pre, 'tools/pre-execute listener must be registered');
	let passed = false;
	const verdict = await pre.fn(exec, async () => {
		passed = true;
		return nextFn();
	});
	return { verdict, passed, guard: ctx.guards[0](exec) };
}

const triggerSessionCreated = (ctx, session = { header: { cwd: '/w', sessionId: 's1' } }) =>
	ctx.listeners.find((l) => l.event === 'session/created').fn(session);

const fire = (ctx, event, arg) =>
	ctx.listeners.filter((l) => l.event === event).forEach((l) => l.fn(arg));

const settle = () => new Promise((resolve) => setImmediate(resolve));

test('shared: invalid hook input fails closed on launcher config and bare payloads', async () => {
	for (const badConfig of [null, undefined, {}, { launcher: [] }, { launcher: [''] }, { launcher: ['ok', 42] }]) {
		assert.throws(() => plugin.apply(fakeCtx(), badConfig), /launcher/);
	}
	const barePayload = plugin.payloadOf({ name: 'write', callId: 'c1', agent: {} });
	assert.equal(barePayload.agent.id, null);
	assert.equal(barePayload.agent.origin, null);
	assert.equal(barePayload.agent.delegationDepth, null);
	assert.equal(barePayload.cwd, null);
	assert.deepEqual(plugin.sessionOf(null), { cwd: null, sessionId: null });

	const ctx = fakeCtx();
	plugin.apply(ctx, {
		launcher: [process.execPath, '-e', 'process.exit(2)', '--'],
		decisionTimeoutMs: 2000,
	});
	const res = await runTool(ctx, call('write'));
	assert.equal(res.verdict.kind, 'deny');
	assert.equal(res.verdict.info.policy_id, 'POL-HOOK-UNJUDGEABLE');
	assert.equal(res.passed, false);
	assert.match(res.guard, /missing/);
});

test('shared: invalid hook output from decision or context process fails closed', async () => {
	const badOutputs = [
		'console.log("not-json")',
		'/* empty stdout */',
		'console.log("{}")',
		'console.log(JSON.stringify({ decision: 123 }))',
		'process.stdout.write("{\\"decision\\":"); process.exit(1)',
	];
	for (const script of badOutputs) {
		const ctx = fakeCtx();
		plugin.apply(ctx, {
			launcher: [process.execPath, '-e', script, '--'],
			decisionTimeoutMs: 2000,
		});
		const res = await runTool(ctx, call('write'));
		assert.equal(res.verdict.kind, 'deny', script);
		assert.equal(res.verdict.info.policy_id, 'POL-HOOK-UNJUDGEABLE', script);
		assert.equal(res.passed, false, script);
		assert.match(res.guard, /missing/, script);
	}

	const ctx2 = fakeCtx();
	const logged = [];
	plugin.apply(ctx2, {
		launcher: [process.execPath, '-e', 'console.log("{}")', '--'],
		decisionTimeoutMs: 2000,
		log: (msg) => logged.push(msg),
	});
	await triggerSessionCreated(ctx2);
	assert.equal(ctx2.sections.length, 0);
	assert.equal(logged.length, 1);
	assert.match(logged[0], /no Architect context/);
});

test('shared: decision timeout kills child and denies write-class calls', async () => {
	const ctx = fakeCtx();
	plugin.apply(ctx, {
		launcher: [process.execPath, '-e', 'setTimeout(() => {}, 10000)', '--'],
		decisionTimeoutMs: 150,
	});
	const res = await runTool(ctx, call('bash'));
	assert.equal(res.verdict.kind, 'deny');
	assert.equal(res.verdict.info.policy_id, 'POL-HOOK-UNJUDGEABLE');
	assert.equal(res.passed, false);
	assert.match(res.guard, /missing/);
});

test('shared: interrupted tool execution never leaves stale allow or bypasses guard', async () => {
	const ctx = fakeCtx();
	plugin.apply(ctx, {
		launcher: [process.execPath, '-e', 'process.stdout.write("{\\"decision\\":\\"all"); process.kill(process.pid, "SIGTERM")', '--'],
		decisionTimeoutMs: 2000,
	});
	const killed = await runTool(ctx, call('edit'));
	assert.equal(killed.verdict.kind, 'deny');
	assert.equal(killed.verdict.info.policy_id, 'POL-HOOK-UNJUDGEABLE');
	assert.match(killed.guard, /missing/);

	const ctx2 = fakeCtx();
	plugin.apply(ctx2, { launcher: ['architect-runtime'], decide: async () => ({ decision: 'allow' }) });
	await assert.rejects(
		runTool(ctx2, call('write'), async () => {
			throw new Error('tool crashed mid-execution');
		}),
		/tool crashed mid-execution/,
	);
	assert.match(ctx2.guards[0](call('write')), /missing/);
	assert.match(ctx2.guards[0](call('mcp__architect-runtime__architect_job_complete')), /missing/);
});

test('DSH only: service unavailable at plugin start degrades context and denies writes without throwing', async () => {
	const ctx = fakeCtx();
	const logged = [];
	const dispose = plugin.apply(ctx, {
		launcher: ['nonexistent-aaf-runtime-binary-xyz'],
		decisionTimeoutMs: 1000,
		log: (msg) => logged.push(msg),
	});

	await triggerSessionCreated(ctx, { header: { cwd: process.cwd(), sessionId: 's-unavail' } });
	assert.equal(ctx.sections.length, 0);
	assert.equal(logged.length, 1);
	assert.match(logged[0], /no Architect context/);

	const writeRes = await runTool(ctx, call('write'));
	assert.equal(writeRes.verdict.kind, 'deny');
	assert.equal(writeRes.verdict.info.policy_id, 'POL-HOOK-UNJUDGEABLE');
	assert.match(writeRes.guard, /missing/);

	const jobRes = await runTool(ctx, call('mcp__architect-runtime__architect_job_complete'));
	assert.equal(jobRes.verdict.kind, 'deny');
	assert.equal(jobRes.verdict.info.policy_id, 'POL-HOOK-UNJUDGEABLE');

	const readRes = await runTool(ctx, call('read'));
	assert.equal(readRes.verdict, 'next');
	assert.equal(readRes.guard, undefined);

	fire(ctx, 'session/disposed', { header: { cwd: process.cwd(), sessionId: 's-unavail' } });
	await settle();
	dispose();
});

test('DSH only: unload mid-run kills pending child, denies in-flight write, and leaves zero registrations', async () => {
	const ctx = fakeCtx();
	let releaseContext;
	const observed = [];
	const dispose = plugin.apply(ctx, {
		launcher: [process.execPath, '-e', 'setTimeout(() => {}, 20000)', '--'],
		decisionTimeoutMs: 20000,
		context: () => new Promise((resolve) => {
			releaseContext = () => resolve('late context after unload');
		}),
		observe: async (payload) => observed.push(payload),
	});

	const pre = ctx.listeners.find((l) => l.event === 'tools/pre-execute');
	const pendingWrite = pre.fn(call('write'), async () => 'next');
	const pendingCtx = triggerSessionCreated(ctx);
	await new Promise((resolve) => setTimeout(resolve, 150));

	dispose();
	assert.equal(ctx.listeners.length, 0);
	assert.equal(ctx.guards.length, 0);
	assert.equal(ctx.sections.length, 0);

	const verdict = await pendingWrite;
	assert.equal(verdict.kind, 'deny');
	assert.equal(verdict.info.policy_id, 'POL-HOOK-UNJUDGEABLE');

	releaseContext();
	await pendingCtx;
	await settle();
	assert.equal(ctx.sections.length, 0, 'late context refresh after unload must not add a section');

	fire(ctx, 'agent/created', rootAgent);
	assert.equal(observed.length, 0, 'disposed plugin must observe nothing');
});

test('DSH only: harness restart resumes enforcement and context cleanly with no DSH session files', async () => {
	const ws = mkdtempSync(join(tmpdir(), 'aaf-dsh-restart-'));
	try {
		mkdirSync(join(ws, '.aaf'), { recursive: true });
		mkdirSync(join(ws, 'architecture'), { recursive: true });
		writeFileSync(
			join(ws, '.aaf', 'pipeline-state.json'),
			JSON.stringify({ schema_version: 'aaf-pipeline-state/v1', state: 'STAGE3_WAVE_AUTHORING', current_state: 'STAGE3_WAVE_AUTHORING', state_revision: 2 }),
			'utf8',
		);

		const statePath = join(ws, '.aaf', 'pipeline-state.json');
		const decideScript = `
			const fs = require('node:fs');
			let buf = '';
			process.stdin.on('data', (c) => buf += c).on('end', () => {
				const p = JSON.parse(buf);
				const st = JSON.parse(fs.readFileSync(${JSON.stringify(statePath)}, 'utf8'));
				if (st.state === 'STAGE3_WAVE_AUTHORING' && p.agent && p.agent.origin !== 'subagent') {
					console.log(JSON.stringify({ decision: 'deny', policy_id: 'POL-RUN-GUARD', reason: 'A run is writing these pages.' }));
				} else {
					console.log(JSON.stringify({ decision: 'allow' }));
				}
			});
		`;
		const contextScript = `console.log(JSON.stringify({ context: 'Architect Agent Framework: Stage 3 active' }))`;

		const ctx1 = fakeCtx();
		const observed1 = [];
		const dispose1 = plugin.apply(ctx1, {
			launcher: [process.execPath, '-e', decideScript, '--'],
			context: async () => 'Architect Agent Framework: Stage 3 active',
			observe: async (p) => observed1.push(p),
		});
		await triggerSessionCreated(ctx1, { header: { cwd: ws, sessionId: 's-before' } });
		const firstDeny = await runTool(ctx1, call('write', { id: 'leader', session: { header: { origin: 'user', delegationDepth: 0, sessionId: 's-before', cwd: ws } } }));
		assert.equal(firstDeny.verdict.kind, 'deny');
		assert.equal(firstDeny.verdict.info.policy_id, 'POL-RUN-GUARD');
		dispose1();

		// Simulated harness restart: fresh Cordis context, same workspace state on disk.
		const ctx2 = fakeCtx();
		const observed2 = [];
		const dispose2 = plugin.apply(ctx2, {
			launcher: [process.execPath, '-e', decideScript, '--'],
			context: async () => {
				const doc = await plugin.runContext([process.execPath, '-e', contextScript, '--'], { cwd: ws, sessionId: 's-after' }, 4000);
				return doc;
			},
			observe: async (p) => observed2.push(p),
		});
		await triggerSessionCreated(ctx2, { header: { cwd: ws, sessionId: 's-after' } });
		assert.equal(ctx2.sections.length, 1);
		assert.match(ctx2.sections[0].text, /Stage 3 active/);

		const restartedDeny = await runTool(ctx2, call('write', { id: 'leader', session: { header: { origin: 'user', delegationDepth: 0, sessionId: 's-after', cwd: ws } } }));
		assert.equal(restartedDeny.verdict.kind, 'deny');
		assert.equal(restartedDeny.verdict.info.policy_id, 'POL-RUN-GUARD');
		assert.equal(restartedDeny.guard, 'A run is writing these pages.');

		const readAfter = await runTool(ctx2, call('read'));
		assert.equal(readAfter.verdict, 'next');
		assert.equal(readAfter.guard, undefined);

		dispose2();
		const allFiles = readdirSync(ws, { recursive: true });
		assert.equal(allFiles.some((f) => String(f).includes('session') && String(f).endsWith('.jsonl')), false);
		assert.ok(existsSync(statePath));
	} finally {
		rmSync(ws, { recursive: true, force: true });
	}
});

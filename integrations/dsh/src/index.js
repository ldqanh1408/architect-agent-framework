// Architect Agent Framework plugin for DeepSeek Harness (SPEC_23). A Cordis plugin: it exports `name`, `inject` and `apply(ctx, config)`.
//
// `config.launcher` is the command that starts architect-runtime on this machine, as a list of strings, with no workspace path (S18.8.1).
// Every registration made by `apply` is undone by the disposer it returns, so an unloaded plugin leaves nothing behind (S23.3 #6).
//
// Enforcement (S23.3 #2, #3): a `tools/pre-execute` listener sends each write-class call (and `architect_job_complete`) to
// `architect-runtime hook pre-tool-use --harness dsh` and returns its decision. One global guard, which DSH runs after every listener and which can only
// deny, backs it up: a write-class call with no stored decision, or a stored deny, is refused. Nothing here ever turns a deny into an allow.

import { spawn } from 'node:child_process';

export const name = 'aaf-architect-dsh';
export const inject = ['tools', 'systemPrompt', 'agents', 'sessions'];

/** The write-class tools of contracts/harnesses/dsh.yml `write_tools`; the install writes the descriptor's own list into the config. */
export const DEFAULT_WRITE_TOOLS = ['write', 'edit', 'str_replace_editor', 'bash', 'pwsh', 'terminal_open', 'terminal_send'];
/** How long the decision process may take before the call is refused: the hook's own budget is 1.74 s, the rest is process start. */
export const DEFAULT_DECISION_TIMEOUT_MS = 4000;
const JOB_COMPLETE = /^mcp__.*__architect_job_complete$/;
const MAX_STORED = 2000;
export const SECTION_NAME = 'aaf-architect';
const SECTION_ORDER = 50;

/** The folder and id of a session, from its header (the shape measured in P02-26) or, failing that, from the event itself. */
export function sessionOf(session) {
	const header = session?.header ?? session?.session?.header ?? {};
	return { cwd: header.cwd ?? session?.cwd ?? null, sessionId: header.sessionId ?? session?.id ?? null };
}

/** @param {unknown} config */
export function launcherOf(config) {
	const launcher = config && typeof config === 'object' ? config.launcher : undefined;
	if (!Array.isArray(launcher) || launcher.length === 0 || !launcher.every((part) => typeof part === 'string' && part !== '')) {
		throw new Error('aaf-architect-dsh: config.launcher must be a non-empty list of strings (the command that starts architect-runtime)');
	}
	return launcher;
}

/** Whether the call is judged by the decision process: a write-class tool, or the worker hand-in through the MCP server. */
export function isJudged(toolName, writeTools) {
	return writeTools.includes(toolName) || JOB_COMPLETE.test(toolName);
}

/**
 * The identity of the caller, read at call time from the agent's session header (measured in P02-26: an `Agent` has no `parentAgent`;
 * `session.header.origin === 'subagent'` and `delegationDepth > 0` mark a helper). No map of agents is kept.
 */
export function identityOf(agent) {
	const header = agent?.session?.header ?? {};
	return { id: agent?.id ?? null, origin: header.origin ?? null, delegationDepth: header.delegationDepth ?? null };
}

/** The call shape architect-runtime reads (hook_protocol.normalize, harness `dsh`). */
export function payloadOf(exec) {
	const header = exec.agent?.session?.header ?? {};
	return {
		callId: exec.callId,
		name: exec.name,
		arguments: exec.arguments ?? {},
		agent: identityOf(exec.agent),
		sessionId: header.sessionId ?? exec.agent?.session?.id ?? (exec.agent?.session?.header?.origin === 'subagent' ? null : exec.agent?.id) ?? null,
		cwd: header.cwd ?? null,
	};
}

/**
 * Ask architect-runtime for a decision: the command in `launcher` plus `hook pre-tool-use --harness dsh`, the call as JSON on stdin.
 * Resolves to the decision document; rejects when the process cannot be started, exits without one, answers garbage, or takes too long.
 */
export function runDecision(launcher, payload, timeoutMs = DEFAULT_DECISION_TIMEOUT_MS, track = new Set()) {
	return new Promise((resolve, reject) => {
		let settled = false;
		const finish = (fn, value) => {
			if (settled) return;
			settled = true;
			clearTimeout(timer);
			fn(value);
		};
		const child = spawn(launcher[0], [...launcher.slice(1), 'hook', 'pre-tool-use', '--harness', 'dsh'], { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true });
		track.add(child);
		child.on('close', () => track.delete(child));
		const timer = setTimeout(() => {
			child.kill();
			finish(reject, new Error(`the decision process did not answer within ${timeoutMs} ms`));
		}, timeoutMs);
		let out = '';
		child.stdout.on('data', (chunk) => (out += chunk));
		child.on('error', (error) => finish(reject, error));
		child.on('close', () => {
			try {
				const doc = JSON.parse(out);
				if (doc && typeof doc === 'object' && typeof doc.decision === 'string') return finish(resolve, doc);
				finish(reject, new Error('the decision process answered no decision'));
			} catch (error) {
				finish(reject, error);
			}
		});
		child.stdin.on('error', () => {});
		child.stdin.end(JSON.stringify(payload));
	});
}

/** The bounded text the Claude SessionStart hook adds, from `hook session-start --harness dsh` run in the session's folder. */
export function runContext(launcher, session, timeoutMs = DEFAULT_DECISION_TIMEOUT_MS, track = new Set()) {
	return new Promise((resolve, reject) => {
		let settled = false;
		const finish = (fn, value) => {
			if (settled) return;
			settled = true;
			clearTimeout(timer);
			fn(value);
		};
		const cwd = typeof session.cwd === 'string' && session.cwd ? session.cwd : undefined;
		const child = spawn(launcher[0], [...launcher.slice(1), 'hook', 'session-start', '--harness', 'dsh'], { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true, cwd });
		track.add(child);
		child.on('close', () => track.delete(child));
		const timer = setTimeout(() => {
			child.kill();
			finish(reject, new Error(`the context process did not answer within ${timeoutMs} ms`));
		}, timeoutMs);
		let out = '';
		child.stdout.on('data', (chunk) => (out += chunk));
		child.on('error', (error) => finish(reject, error));
		child.on('close', () => {
			try {
				const doc = JSON.parse(out);
				if (typeof doc?.context === 'string' && doc.context !== '') return finish(resolve, doc.context);
				finish(reject, new Error('the context process answered no text'));
			} catch (error) {
				finish(reject, error);
			}
		});
		child.stdin.on('error', () => {});
		child.stdin.end(JSON.stringify({ cwd: session.cwd ?? null, session_id: session.sessionId ?? null }));
	});
}

/** The observed events (S23.3 #5): appended to the run journal by `hook observe --harness dsh`, which decides nothing. */
export const OBSERVED_EVENTS = ['session/created', 'session/disposed', 'agent/created', 'agent/disposed'];

/** The payload of one observed event: the session and agent ids and the folder, whichever of them the event carried. */
export function observePayload(event, arg) {
	const agent = arg?.session ? arg : arg?.agent ? arg.agent : arg;
	const isAgentEvent = event.startsWith('agent/');
	const session = isAgentEvent ? agent?.session : arg;
	const header = session?.header ?? {};
	return {
		event,
		sessionId: header.sessionId ?? session?.id ?? null,
		cwd: header.cwd ?? session?.cwd ?? null,
		agent: isAgentEvent ? identityOf(agent) : { id: null, origin: null, delegationDepth: null },
	};
}

/** Fire and forget: one `hook observe` process per event, tracked so that unloading kills a pending one. Resolves whether or not it worked. */
export function runObserve(launcher, payload, track, timeoutMs = DEFAULT_DECISION_TIMEOUT_MS) {
	return new Promise((resolve) => {
		let child;
		try {
			child = spawn(launcher[0], [...launcher.slice(1), 'hook', 'observe', '--harness', 'dsh'], { stdio: ['pipe', 'ignore', 'ignore'], windowsHide: true, cwd: typeof payload.cwd === 'string' && payload.cwd ? payload.cwd : undefined });
		} catch {
			return resolve(false);
		}
		track.add(child);
		const timer = setTimeout(() => child.kill(), timeoutMs);
		const done = (ok) => {
			clearTimeout(timer);
			track.delete(child);
			resolve(ok);
		};
		child.on('error', () => done(false));
		child.on('close', (code) => done(code === 0));
		child.stdin.on('error', () => {});
		child.stdin.end(JSON.stringify(payload));
	});
}

/**
 * @param {any} ctx the Cordis context with the services named in `inject`
 * @param {{launcher?: string[], writeTools?: string[], decisionTimeoutMs?: number, decide?: (payload: object) => Promise<any>, context?: (session: object) => Promise<string>, observe?: (payload: object) => Promise<unknown>, log?: (message: string) => void}} config
 *   `decide` replaces the decision process (tests only).
 * @returns {() => void} the disposer that removes everything this call registered
 */
export function apply(ctx, config) {
	const launcher = launcherOf(config);
	const writeTools = Array.isArray(config.writeTools) && config.writeTools.length ? config.writeTools : DEFAULT_WRITE_TOOLS;
	const decide = typeof config.decide === 'function' ? config.decide : (payload) => runDecision(launcher, payload, config.decisionTimeoutMs ?? DEFAULT_DECISION_TIMEOUT_MS, children);
	const disposers = [];
	const children = new Set();
	const contextOfSession = typeof config.context === 'function' ? config.context : (session) => runContext(launcher, session, config.decisionTimeoutMs ?? DEFAULT_DECISION_TIMEOUT_MS, children);
	const log = typeof config.log === 'function' ? config.log : (message) => ctx.logger?.warn?.(message);
	/** decisions by execution object, with the registry token as a second key; a call with neither stored is refused by the guard */
	let byExec = new WeakMap();
	let byToken = new Map();

	const store = (exec, decision) => {
		byExec.set(exec, decision);
		if (exec.token !== undefined) {
			if (byToken.size >= MAX_STORED) byToken.delete(byToken.keys().next().value);
			byToken.set(exec.token, decision);
		}
	};
	const found = (exec) => byExec.get(exec) ?? (exec.token !== undefined ? byToken.get(exec.token) : undefined);

	disposers.push(
		ctx.on('tools/pre-execute', async (exec, next) => {
			if (!isJudged(exec.name, writeTools)) return next();
			let doc;
			try {
				doc = await decide(payloadOf(exec));
			} catch {
				// no decision: nothing is stored, so the guard refuses too; this reason reaches the model
				return { kind: 'deny', reason: 'the Architect decision process did not answer, so this call was not allowed', info: { policy_id: 'POL-HOOK-UNJUDGEABLE', recovery: 'Try the call again; run `architect-runtime doctor` if it keeps failing.' } };
			}
			store(exec, doc);
			if (doc.decision === 'deny') {
				return { kind: 'deny', reason: doc.reason ?? 'the Architect runtime denied this call', info: { policy_id: doc.policy_id ?? null, decision_id: doc.decision_id ?? null, recovery: doc.recovery ?? null } };
			}
			return next();
		}),
	);

	disposers.push(
		ctx.tools.guard((exec) => {
			if (!isJudged(exec.name, writeTools)) return undefined;
			const doc = found(exec);
			if (!doc) return 'the Architect decision for this call is missing, so it is refused';
			if (doc.decision === 'deny') return doc.reason ?? 'the Architect runtime denied this call';
			return undefined;
		}),
	);

	// Context (S23.3 #1): one section holding the text the Claude SessionStart hook adds; refreshed when a session is created. When the text is
	// unavailable the section is removed (empty) and the reason is logged.
	const observe = typeof config.observe === 'function' ? config.observe : (payload) => runObserve(launcher, payload, children, config.decisionTimeoutMs ?? DEFAULT_DECISION_TIMEOUT_MS);
	let section = null;
	let disposed = false;
	const clearSection = () => {
		if (section) section.dispose();
		section = null;
	};
	const refresh = async (session) => {
		let text;
		try {
			text = await contextOfSession(session ?? {});
		} catch (error) {
			if (!disposed) clearSection();
			log(`aaf-architect-dsh: no Architect context for this session: ${error?.message ?? error}`);
			return;
		}
		if (disposed) return;
		clearSection();
		const dispose = ctx.systemPrompt.section({ name: SECTION_NAME, order: SECTION_ORDER, text });
		section = { dispose };
	};
	disposers.push(ctx.on('session/created', (session) => refresh(sessionOf(session))));
	// Observation (S23.3 #5): it never decides, never throws into the host and never waits for the process.
	for (const event of OBSERVED_EVENTS) {
		disposers.push(
			ctx.on(event, (arg) => {
				if (disposed) return;
				try {
					Promise.resolve(observe(observePayload(event, arg))).catch(() => {});
				} catch {
					// an observer that cannot run changes nothing
				}
			}),
		);
	}

	return () => {
		disposed = true;
		clearSection();
		for (const child of children) child.kill();
		children.clear();
		for (const dispose of disposers.splice(0).reverse()) dispose();
		byExec = new WeakMap();
		byToken = new Map();
	};
}

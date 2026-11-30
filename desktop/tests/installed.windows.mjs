import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
import { mkdir, mkdtemp, readdir, readFile, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as delay } from 'node:timers/promises';
import { promisify } from 'node:util';
import { chromium } from 'playwright';

assert.equal(process.platform, 'win32');
assert.equal(process.env.GITHUB_ACTIONS, 'true', 'Run on a GitHub Actions Windows runner');
const [installer, python] = process.argv.slice(2);
assert(installer && python, 'Pass the installer and fixture Python executable');
const execute = promisify(execFile);
const scratch = await mkdtemp(join(process.env.RUNNER_TEMP, 'replicants-installed-'));
const install = join(scratch, 'installed');
const data = join(scratch, 'data');
const evidence = join(process.env.RUNNER_TEMP, 'replicants-beta-evidence');
const control = join(scratch, 'control.json');
const env = {
  ...process.env,
  REPLICANTS_DATA_HOME: data,
  REPLICANTS_SESSION_PATH: join(scratch, 'session.json'),
  REPLICANTS_VERIFY_HIDDEN: '1',
  REPLICANTS_VERIFY_CONTROL_PATH: control,
};
const name = 'Pip 青';
const message = 'Hello from installed acceptance';
const endpoint = 'http://127.0.0.1:9223';
const report = { checks: [] };
const children = [];

function launch(file, args, options = {}) {
  const child = spawn(file, args, { cwd: scratch, env, windowsHide: true, stdio: 'ignore', ...options });
  const done = new Promise((resolve, reject) => {
    child.once('error', reject);
    child.once('exit', code => resolve(code));
  });
  done.catch(() => {});
  children.push(child);
  return { child, done };
}

async function waitFor(description, predicate, timeout = 30_000) {
  const deadline = Date.now() + timeout;
  do {
    const value = await predicate();
    if (value) return value;
    await delay(250);
  } while (Date.now() < deadline);
  throw new Error(`Timed out waiting for ${description}`);
}

async function httpReady(url) {
  try {
    return (await fetch(url, { signal: AbortSignal.timeout(1000) })).ok;
  } catch {
    return false;
  }
}

function panel(browser, view, timeout) {
  return waitFor(`the ${view} window`, () => browser.contexts()[0]?.pages().find(page => {
    return page.url().includes(`?view=${view}`);
  }), timeout);
}

async function text(locator, expected, timeout) {
  await locator.waitFor({ timeout });
  await waitFor(expected, async () => (await locator.textContent({ timeout: 2000 }))?.includes(expected), timeout);
}

async function openApp(executable) {
  const app = launch(executable, []);
  await waitFor('the installed WebView2', async () => app.child.exitCode === null && await httpReady(`${endpoint}/json/version`));
  const browser = await chromium.connectOverCDP(endpoint, { timeout: 10_000 });
  await writeFile(control, JSON.stringify({ kind: 'home' }));
  return { app, browser, home: await panel(browser, 'home') };
}

async function quit({ app, home }) {
  await home.getByRole('button', { name: 'Save and quit' }).click({ timeout: 15_000 });
  await waitFor('Save and quit to exit the installed app', () => app.child.exitCode !== null, 45_000);
  assert.equal(await app.done, 0);
  await waitFor('the verification WebView2 to stop', async () => !await httpReady(`${endpoint}/json/version`));
}

async function send(chat, value) {
  await chat.getByRole('textbox', { name: 'Say something' }).fill(value, { timeout: 15_000 });
  await chat.getByRole('button', { name: 'Send', exact: true }).click({ timeout: 15_000 });
  const turn = chat.locator('.message.person').filter({ hasText: value });
  await text(turn.locator('small'), 'completed', 30_000);
}

async function checkReader() {
  const backend = join(install, 'backend', 'replicants-brain.exe');
  const fixture = [
    'import base64, io',
    'from pypdf import PdfWriter',
    'writer = PdfWriter()',
    'writer.add_blank_page(width=100, height=100)',
    'data = io.BytesIO()',
    'writer.write(data)',
    'print(base64.b64encode(data.getvalue()).decode())',
  ].join('\n');
  const { stdout } = await execute(resolve(python), ['-c', fixture], { timeout: 10_000 });
  const launcher = launch(backend, ['room-reader'], { stdio: ['pipe', 'pipe', 'ignore'] });
  const lines = createInterface({ input: launcher.child.stdout });
  const replies = [];
  lines.on('line', value => { replies.push(value); });
  launcher.child.stdin.on('error', () => {});
  const requests = [
    { op: 'show', page: { title: 'Room fixture', text: message } },
    { op: 'pdf', bytes: stdout.trim(), pages: '1' },
  ];
  launcher.child.stdin.end(requests.map(request => JSON.stringify(request) + '\n').join(''));
  try {
    await waitFor('the packaged reader responses', () => replies.length === requests.length);
    const [response, pdf] = replies.map(line => JSON.parse(line));
    assert.equal(response.ok, true);
    assert(response.page_text.includes(message));
    assert.equal(Buffer.from(response.image, 'base64').subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
    assert.equal(pdf.ok, true);
    assert.deepEqual(pdf.pages, [1]);
    await waitFor('the packaged room launcher to exit', () => launcher.child.exitCode !== null);
    assert.equal(await launcher.done, 0);
  } finally {
    lines.close();
  }
}

function processExists(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    if (error.code === 'ESRCH') return false;
    throw error;
  }
}

async function checkComputer({ hardKill = false } = {}) {
  const backend = join(install, 'backend', 'replicants-brain.exe');
  const parentFixture = [
    "const { spawn } = require('node:child_process');",
    "const child = spawn(process.argv[1], ['room-computer'], { windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] });",
    'console.log(JSON.stringify({ launcher: child.pid }));',
    'process.stdin.pipe(child.stdin);',
    'child.stdout.pipe(process.stdout);',
  ].join('\n');
  const io = { stdio: ['pipe', 'pipe', 'ignore'] };
  const owner = hardKill ? launch(process.execPath, ['-e', parentFixture, backend], io)
    : launch(backend, ['room-computer'], io);
  const replies = [];
  const lines = createInterface({ input: owner.child.stdout });
  lines.on('line', value => { replies.push(value); });
  owner.child.stdin.on('error', () => {});
  const next = async () => JSON.parse(await waitFor('the computer receipt', () => replies.shift()));
  const request = async value => {
    owner.child.stdin.write(JSON.stringify(value) + '\n');
    return next();
  };
  try {
    const launcher = hardKill ? (await next()).launcher : owner.child.pid;
    const limits = await request({ op: 'limits' });
    assert.equal(limits.ok, true);
    assert.equal(limits.disk_bytes, 1000000);
    assert.deepEqual(limits.job, { processes: 1, memory_bytes: 256 * 1024 * 1024, cpu_seconds: 12, kill_on_close: true });
    assert.equal(processExists(limits.pid), true);
    const bytes = Buffer.from(message).toString('base64');
    const value = await request({ op: 'write', path: 'project/note.txt', bytes });
    assert.deepEqual(value, { ok: true, files: { 'project/note.txt': bytes } });
    assert.deepEqual(await request({ op: 'read', path: '../outside', files: value.files }),
      { ok: false, error: 'invalid_room_path' });

    if (hardKill) process.kill(owner.child.pid, 'SIGKILL');
    else owner.child.stdin.end();
    await waitFor('the Room computer worker and launcher to stop', () => {
      return !processExists(limits.pid) && !processExists(launcher);
    });
    if (!hardKill) assert.equal(await owner.done, 0);
  } finally {
    lines.close();
  }
}

await mkdir(evidence, { recursive: true });
try {
  const setup = launch(resolve(installer), ['/S', `/D=${install}`], { windowsVerbatimArguments: true });
  await waitFor('the silent installer to exit', () => setup.child.exitCode !== null, 120_000);
  assert.equal(await setup.done, 0, 'NSIS installation must succeed');
  const executableNames = (await readdir(install)).filter(file => file.endsWith('.exe') && !/^uninstall/i.test(file));
  assert.equal(executableNames.length, 1, `Expected one installed app, found ${executableNames.join(', ')}`);
  const executable = join(install, executableNames[0]);
  report.checks.push('silent install');
  const releases = 'https://github.com/Replicants-AI/replicants/releases';
  assert((await readFile(executable)).includes(Buffer.from(releases)), 'The installed app must link to its public releases');
  report.release_url = releases;
  await checkReader();
  report.checks.push('installed AppContainer reader rendered fixture text');
  report.checks.push('installed AppContainer reader extracted a PDF page');
  await checkComputer();
  await checkComputer({ hardKill: true });
  report.checks.push('installed Room computer handled files and stopped on quit and parent kill');

  const fixture = launch(resolve(python), [resolve(import.meta.dirname, '../../scripts/beta_mock_ollama.py')]);
  const ollama = 'http://127.0.0.1:11435';
  await waitFor('the localhost inference fixture', async () => fixture.child.exitCode === null && await httpReady(`${ollama}/api/version`));
  await mkdir(data, { recursive: true });
  await writeFile(join(data, 'desktop-settings.json'), JSON.stringify({
    ollama_url: ollama, runtime: 'external', chat_model: 'beta-fixture', embedding_model: 'beta-memory',
    ambient: false, hide_fullscreen: false,
  }));

  const first = await openApp(executable);
  await text(first.home.locator('#setup-title'), 'Ready for a life.');
  report.checks.push('installed shell and backend setup');
  await first.home.getByRole('button', { name: 'Welcome a new Replicant' }).click({ timeout: 15_000 });
  const birth = await panel(first.browser, 'birth');
  await birth.getByLabel('Gestation, in seconds').fill('5', { timeout: 15_000 });
  await birth.getByRole('button', { name: 'Conceive', exact: true }).click({ timeout: 15_000 });
  const chat = await panel(first.browser, 'conversation', 75_000);
  await text(chat.locator('#conversation-name'), 'A name for a new life');
  await send(chat, name);
  await text(first.home.locator('#life-name'), name);
  await send(chat, message);
  await text(chat.locator('.message.replicant p').last(), 'hello from the protocol fixture');
  report.checks.push('birth, naming and conversation with localhost inference');
  await quit(first);
  report.checks.push('checkpoint and quit');

  await writeFile(control, '{}');
  const reopened = await openApp(executable);
  await text(reopened.home.locator('#setup-title'), 'Ready for a life.');
  await reopened.home.getByRole('button', { name: `Open ${name}`, exact: true }).click({ timeout: 15_000 });
  await text(reopened.home.locator('#life-name'), name);
  await reopened.home.locator('#living').getByRole('button', { name: 'Conversation', exact: true }).click({ timeout: 15_000 });
  const restoredChat = await panel(reopened.browser, 'conversation');
  await text(restoredChat.locator('.message.person p').filter({ hasText: message }), message);
  await quit(reopened);
  report.checks.push('reopened life and saved conversation');
} catch (error) {
  report.error = String(error);
  throw error;
} finally {
  for (const child of children.reverse()) {
    if (child.pid && child.exitCode === null) {
      await execute('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { timeout: 10_000 }).catch(() => {});
    }
  }
  await writeFile(join(evidence, 'installed-acceptance.json'), JSON.stringify(report, null, 2) + '\n');
}

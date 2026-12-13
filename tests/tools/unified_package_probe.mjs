// Diagnostic Node du launcher CLI gelé, sans Python ni FFmpeg du poste.
import { randomUUID } from 'node:crypto';
import { mkdir, readdir, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { readCapabilities, startTranscription } from '../../examples/sonalpi-cli-client.mjs';

const [cliArgument, directoryArgument] = process.argv.slice(2);
const cli = resolve(cliArgument), directory = resolve(directoryArgument);
await mkdir(directory, { recursive: false });
let report = { status: 'running' };
try {
  const capabilities = await readCapabilities({ executable: cli });
  const defaults = capabilities.runtime_defaults;
  if (!defaults?.engine_build || !defaults?.project_root || !defaults?.ffmpeg)
    throw new Error('Chemins du runtime gelé absents des capacités');
  const source = join(directory, 'silence été.wav');
  const pcm = Buffer.alloc(16000 * 3 * 2);
  const header = Buffer.alloc(44);
  header.write('RIFF', 0); header.writeUInt32LE(36 + pcm.length, 4); header.write('WAVEfmt ', 8);
  header.writeUInt32LE(16, 16); header.writeUInt16LE(1, 20); header.writeUInt16LE(1, 22);
  header.writeUInt32LE(16000, 24); header.writeUInt32LE(32000, 28); header.writeUInt16LE(2, 32);
  header.writeUInt16LE(16, 34); header.write('data', 36); header.writeUInt32LE(pcm.length, 40);
  await writeFile(source, Buffer.concat([header, pcm]));
  const work = join(directory, 'work');
  async function run(label, options = {}, cancelImmediately = false) {
    const request = { protocol_version: 1, run_id: randomUUID().replaceAll('-', ''), source,
      work_dir: work, output: join(directory, label + '.srt'), ...defaults, ...options };
    const path = join(directory, label + '.json');
    await writeFile(path, JSON.stringify(request));
    const events = [];
    let task;
    task = await startTranscription({ executable: cli, requestPath: path, onEvent(event) {
      events.push(event);
      if (cancelImmediately && event.event === 'started') task.cancel();
    } });
    return { task, events };
  }
  const first = await run('first');
  const result = await first.task.promise;
  if (result.result.cues.length !== 0) throw new Error('Parole inattendue sur le silence');
  const stages = new Set(first.events.filter(e => e.event === 'progress').map(e => e.phase));
  if (!stages.has('asr') || !stages.has('diarization')) throw new Error('Progression incomplète');
  const before = await readdir(join(work, 'engine-runs'));
  if (before.length !== 1) throw new Error('Un seul lancement natif attendu');
  const second = await run('second', { output: join(directory, 'second.vtt'), format: 'vtt' });
  const reused = await second.task.promise;
  const after = await readdir(join(work, 'engine-runs'));
  if (JSON.stringify(result.result) !== JSON.stringify(reused.result) || before.length !== after.length)
    throw new Error('Le réexport a changé le résultat ou relancé le worker');
  if (second.events.some(e => e.event === 'progress')) throw new Error('Une phase réutilisée ne doit pas recalculer');
  const cancelled = await run('cancelled', { work_dir: join(directory, 'cancel-work') }, true);
  let cancellation = false;
  try { await cancelled.task.promise; } catch (error) {
    if (error.code !== 'cancelled' || error.exitCode !== 130) throw error;
    cancellation = true;
  }
  if (!cancellation) throw new Error('Annulation du launcher non observée');
  report = { status: 'completed', protocol_version: 1, result_schema: 1, cues: 0,
    progress_phases: [...stages], native_launches: 1, reexport_without_worker: true, cancellation: true,
    runtime_defaults: defaults };
} catch (error) {
  report = { status: 'failed', error: error.stack ?? String(error) };
  process.exitCode = 1;
} finally {
  await writeFile(join(directory, 'report.json'), JSON.stringify(report, null, 2));
}

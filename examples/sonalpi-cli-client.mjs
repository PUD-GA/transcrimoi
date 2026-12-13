// Adaptateur Node/Electron sans dépendance à Qt ni au protocole privé du moteur.
// À appeler dans le processus principal Electron, pas dans un renderer privilégié.
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { createHash } from 'node:crypto';
import { open, readFile, realpath } from 'node:fs/promises';
import { isAbsolute, join } from 'node:path';

const MAX_LINE = 65536;
const MAX_RESULT = 128 * 1024 * 1024; // Politique de cet exemple, pas une limite de l'API.
const decoder = new TextDecoder('utf-8', { fatal: true });
const phases = ['backend_verification', 'verification', 'audio', 'asr', 'diarization', 'assignment', 'export'];
const units = { loading: 'activity', vad: 'activity', encoding: 'segments', decoding: 'segments', diarization: 'seconds' };

export async function readCapabilities({ executable, argsPrefix = [] }) {
  const { stdout } = await promisify(execFile)(executable,
    [...argsPrefix, 'api', '--protocol-version', '1', 'capabilities'],
    { encoding: 'utf8', windowsHide: true, timeout: 5000, maxBuffer: MAX_LINE });
  const message = JSON.parse(stdout);
  if (message.protocol_version !== 1 || message.run_id !== null || message.seq !== 1 || message.event !== 'capabilities' ||
      !message.capabilities?.protocol_versions?.includes(1) || !message.capabilities?.result_schema_versions?.includes(1))
    throw new Error('API ou schéma de résultat incompatible');
  return message.capabilities;
}

async function verifiedResult(request, terminal) {
  const descriptor = terminal.result;
  if (descriptor?.schema_version !== 1 || !isAbsolute(descriptor.path ?? '') ||
      !/^[0-9a-f]{64}$/.test(descriptor.sha256 ?? '') || !Number.isSafeInteger(descriptor.bytes) ||
      descriptor.bytes < 1 || descriptor.bytes > MAX_RESULT) throw new Error('Résultat API incompatible');
  const expected = join(await realpath(request.work_dir), 'api-runs', request.run_id, 'result.json');
  if (await realpath(descriptor.path) !== expected) throw new Error('Chemin du résultat hors de l’exécution attendue');
  const handle = await open(expected, 'r');
  let bytes;
  try {
    const stat = await handle.stat();
    if (!stat.isFile() || stat.size !== descriptor.bytes) throw new Error('Taille du résultat incorrecte');
    // Lecture bornée, même si un autre processus modifie le fichier après stat().
    const chunks = [];
    let total = 0;
    while (true) {
      const buffer = Buffer.alloc(Math.min(65536, descriptor.bytes - total + 1));
      const { bytesRead } = await handle.read(buffer);
      if (bytesRead === 0) break;
      total += bytesRead;
      if (total > descriptor.bytes) throw new Error('Résultat modifié pendant sa lecture');
      chunks.push(buffer.subarray(0, bytesRead));
    }
    bytes = Buffer.concat(chunks, total);
  } finally {
    await handle.close();
  }
  if (bytes.length !== descriptor.bytes || createHash('sha256').update(bytes).digest('hex') !== descriptor.sha256)
    throw new Error('Empreinte du résultat incorrecte');
  const result = JSON.parse(decoder.decode(bytes));
  if (result.schema_version !== 1 || result.job_id !== terminal.job_id ||
      !Array.isArray(result.words) || !Array.isArray(result.turns) || !Array.isArray(result.cues))
    throw new Error('Schéma du résultat non pris en charge');
  return result;
}

/**
 * executable : Python préparé aujourd'hui, launcher autonome CLI après packaging.
 * argsPrefix : ['-m', 'transcrimoi'] avec Python ; [] avec un futur launcher CLI.
 * Garder stdin ouvert jusqu'au terminal. Drainer stdout ET stderr sans bloquer.
 * Importer le résultat seulement après résolution de promise (terminal + sortie 0).
 */
export async function startTranscription({ executable, argsPrefix = [], requestPath, onEvent = () => {} }) {
  if (!isAbsolute(requestPath)) throw new Error('Chemin de requête absolu requis');
  const requestBytes = await readFile(requestPath);
  if (requestBytes.length > MAX_LINE) throw new Error('Requête trop longue');
  const request = JSON.parse(decoder.decode(requestBytes));
  if (request.protocol_version !== 1 || typeof request.run_id !== 'string' ||
      !/^[0-9a-f]{32}$/.test(request.run_id) || !isAbsolute(request.work_dir ?? ''))
    throw new Error('Requête API incompatible');
  const child = spawn(executable, [...argsPrefix, 'api', '--protocol-version', '1', 'run', '--request', requestPath], {
    shell: false, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'],
  });
  let pending = Buffer.alloc(0);
  let nextSeq = 1;
  let terminal = null;
  let failure = null;
  let cancelSent = false;
  let settled = false;
  let diagnostics = Buffer.alloc(0);
  let resolvePromise, rejectPromise;
  const promise = new Promise((resolve, reject) => { resolvePromise = resolve; rejectPromise = reject; });
  promise.catch(() => {}); // Pas d'unhandledRejection avant que l'hôte ne récupère le handle.

  function cancel() {
    if (terminal || cancelSent || child.stdin.destroyed || child.stdin.writableEnded) return;
    cancelSent = true;
    child.stdin.write(JSON.stringify({ protocol_version: 1, run_id: request.run_id, command: 'cancel' }) + '\n');
  }
  function disconnect() {
    if (!child.stdin.destroyed && !child.stdin.writableEnded) child.stdin.end();
  }
  function fail(error) {
    failure ??= error;
    cancel();
    disconnect(); // EOF demande aussi l'arrêt portable du calcul et de ses enfants.
  }
  function event(line) {
    const value = JSON.parse(decoder.decode(line));
    const rejectedBeforeStart = nextSeq === 1 && value.event === 'error' && value.run_id === null;
    if (terminal || value.protocol_version !== 1 || (!rejectedBeforeStart && value.run_id !== request.run_id) ||
        !Number.isSafeInteger(value.seq) || value.seq !== nextSeq++) throw new Error('Séquence ou version API invalide');
    if (!['started', 'phase', 'progress', 'completed', 'cancelled', 'error'].includes(value.event))
      throw new Error('Événement API inconnu');
    if (value.event === 'phase' && (!phases.includes(value.phase) || !['started', 'completed', 'reused'].includes(value.status)))
      throw new Error('Phase API invalide');
    if (value.event === 'progress' && (!['asr', 'diarization'].includes(value.phase) || !Object.hasOwn(units, value.stage) ||
        units[value.stage] !== value.unit || (value.phase === 'asr' ? value.stage === 'diarization' : !['loading', 'diarization'].includes(value.stage)) ||
        !Number.isFinite(value.completed) || !Number.isFinite(value.total) || value.completed < 0 || value.completed > value.total ||
        (value.unit !== 'seconds' && (!Number.isInteger(value.completed) || !Number.isInteger(value.total)))))
      throw new Error('Mesure de progression invalide');
    if (['completed', 'cancelled', 'error'].includes(value.event)) terminal = value;
    onEvent(value); // Relayer rapidement vers webContents.send(...), pas de calcul lourd ici.
  }
  child.stdout.on('data', chunk => {
    if (failure) return; // Continuer à drainer même après une faute du client.
    try {
      let offset = 0;
      while (offset < chunk.length) {
        const newline = chunk.indexOf(10, offset);
        const end = newline < 0 ? chunk.length : newline + 1;
        const part = chunk.subarray(offset, end);
        if (pending.length + part.length > MAX_LINE) throw new Error('Ligne API trop longue');
        pending = Buffer.concat([pending, part]);
        if (newline >= 0) { event(pending); pending = Buffer.alloc(0); }
        offset = end;
      }
    } catch (error) { fail(error); }
  });
  child.stdout.on('end', () => { if (pending.length && !failure) fail(new Error('Événement API tronqué')); });
  child.stderr.on('data', chunk => { diagnostics = Buffer.concat([diagnostics, chunk]).subarray(-8192); });
  child.stdin.on('error', error => { if (!terminal && !cancelSent) fail(error); });
  child.on('error', error => { if (!settled) { settled = true; rejectPromise(error); } });
  child.on('close', async (code, signal) => {
    if (settled) return;
    settled = true;
    try {
      if (failure) throw failure;
      if (code !== 0 || terminal?.event !== 'completed') {
        const error = new Error(terminal?.error?.message ?? (terminal?.event === 'cancelled'
          ? 'Transcription annulée' : `API arrêtée sans succès (${code ?? signal}) : ${diagnostics.toString('utf8')}`));
        error.code = terminal?.error?.code ?? (terminal?.event === 'cancelled' ? 'cancelled' : 'transport_error');
        error.reason = terminal?.reason;
        error.exitCode = code;
        throw error;
      }
      resolvePromise({ event: terminal, result: await verifiedResult(request, terminal) });
    } catch (error) { rejectPromise(error); }
  });
  return { child, cancel, disconnect, promise };
}

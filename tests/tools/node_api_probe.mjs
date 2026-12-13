// Hôte Node d'essai : client d'exemple réel, pas une simulation de l'API.
import { writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { readCapabilities, startTranscription } from '../../examples/sonalpi-cli-client.mjs';

const [executable, prefixJson, requestPath, action = 'normal'] = process.argv.slice(2);
const events = [];
let task;
try {
  await readCapabilities({ executable, argsPrefix: JSON.parse(prefixJson) });
  task = await startTranscription({ executable, argsPrefix: JSON.parse(prefixJson), requestPath,
    onEvent(event) {
      events.push(event);
      if (event.event === 'progress') {
        if (action === 'cancel') task.cancel();
        if (action === 'disconnect') task.disconnect();
        if (action === 'release') writeFileSync(join(dirname(requestPath), 'fake-engine-scenario.continue'), '');
      }
      if (event.event === 'completed' && action === 'tamper')
        writeFileSync(event.result.path, Buffer.alloc(event.result.bytes, 120));
    },
  });
  const { event, result } = await task.promise;
  console.log(JSON.stringify({ ok: true, events: events.map(e => e.event),
    progress: events.filter(e => e.event === 'progress'), terminal: event.event,
    result_schema: result.schema_version, words: result.words.length, segments: result.cues.length }));
} catch (error) {
  console.log(JSON.stringify({ ok: false, code: error.code ?? 'client_error', message: error.message,
    reason: error.reason, exit_code: error.exitCode, events: events.map(e => e.event) }));
}

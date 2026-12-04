import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const tooling = fileURLToPath(new URL('.', import.meta.url));
const lock = JSON.parse(readFileSync(new URL('package-lock.json', import.meta.url), 'utf8'));
const pin = lock.packages['node_modules/skills'].version;
const installed = new URL('node_modules/skills/package.json', import.meta.url);

try {
  const local = JSON.parse(readFileSync(installed, 'utf8'));
  if (local.version !== pin) {
    throw new Error(`expected Skills CLI ${pin}, found ${local.version}`);
  }
} catch (error) {
  console.error(`Run npm ci in the installer tooling directory: ${error.message}`);
  process.exit(2);
}

const result = spawnSync('npx', [
  '--offline',
  `--prefix=${tooling}`,
  '--yes',
  `--package=skills@${pin}`,
  '--',
  process.execPath,
  fileURLToPath(new URL('node_modules/skills/bin/cli.mjs', import.meta.url)),
  ...process.argv.slice(2),
], {
  env: { ...process.env, DISABLE_TELEMETRY: '1', DO_NOT_TRACK: '1' },
  stdio: 'inherit',
});

if (result.error) {
  console.error(`Cannot run npx: ${result.error.message}`);
}
process.exit(result.status ?? 2);

import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const next = fileURLToPath(new URL('../node_modules/next/dist/bin/next', import.meta.url))
const result = spawnSync(
  process.execPath,
  [next, 'start', '--hostname', '127.0.0.1', ...process.argv.slice(2)],
  { stdio: 'inherit', env: { ...process.env, NEXT_TELEMETRY_DISABLED: '1' } },
)
process.exitCode = result.status ?? 1

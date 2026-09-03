// Bundles the StoryCard basket component test (which imports a .jsx file that
// `node --test` cannot load directly) with rolldown, then runs the bundle.
// Invoked from the `test` npm script so `npm test` stays green.
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const entry = join(here, 'story-card-basket.bundle-src.mjs')
const outfile = join(here, '.story-card-basket.bundle.mjs')

const bundle = spawnSync(
  process.execPath,
  [join(here, 'bundle-test.mjs'), entry, outfile],
  { stdio: 'inherit' },
)
if (bundle.status !== 0) process.exit(bundle.status ?? 1)

const run = spawnSync(process.execPath, ['--test', outfile], { stdio: 'inherit' })
process.exit(run.status ?? 1)

import { build } from 'rolldown'

const entry = process.argv[2]
const outfile = process.argv[3]

await build({
  input: entry,
  platform: 'node',
  write: false,
  output: {
    format: 'esm',
  },
  external: ['jsdom'],
  resolve: {
    // rolldown resolves node_modules from the project root
  },
}).then(async (result) => {
  const { writeFile } = await import('node:fs/promises')
  const output = result.output[0]
  await writeFile(outfile, output.code)
  console.log('bundled', entry, '->', outfile, `(${output.code.length} bytes)`)
})

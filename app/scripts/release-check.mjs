// Uso: node scripts/release-check.mjs vX.Y.Z — imprime as notas da release ou falha.
import { readFileSync } from 'node:fs';

import { releaseCheck } from './releaseCheck.ts';

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');

try {
  console.log(
    releaseCheck({
      tag: process.argv[2] ?? '',
      appJsonVersion: JSON.parse(read('../app.json')).expo.version,
      packageVersion: JSON.parse(read('../package.json')).version,
      changelog: read('../../CHANGELOG.md'),
    }),
  );
} catch (error) {
  console.error(error.message);
  process.exit(1);
}

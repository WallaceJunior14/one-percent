/** Confere se a tag, as versões e o CHANGELOG falam da mesma versão e devolve as notas da release. */
export function releaseCheck({
  tag,
  appJsonVersion,
  packageVersion,
  changelog,
}: {
  tag: string;
  appJsonVersion: string;
  packageVersion: string;
  changelog: string;
}): string {
  const match = /^v(\d+\.\d+\.\d+)$/.exec(tag);
  if (match === null) {
    throw new Error(`A tag precisa ter o formato vX.Y.Z: ${tag}`);
  }
  const version = match[1];
  if (appJsonVersion !== version) {
    throw new Error(`app.json está na versão ${appJsonVersion}, mas a tag é ${tag}`);
  }
  if (packageVersion !== version) {
    throw new Error(`package.json está na versão ${packageVersion}, mas a tag é ${tag}`);
  }
  const notes = changelogSection(changelog, version);
  if (notes === '') {
    throw new Error(`CHANGELOG.md não tem uma seção preenchida para ${version}`);
  }
  return notes;
}

function changelogSection(changelog: string, version: string): string {
  const lines = changelog.split(/\r?\n/);
  const start = lines.findIndex((line) => line.startsWith(`## [${version}]`));
  if (start === -1) return '';
  const end = lines.findIndex((line, index) => index > start && line.startsWith('## '));
  return lines
    .slice(start + 1, end === -1 ? undefined : end)
    .join('\n')
    .trim();
}

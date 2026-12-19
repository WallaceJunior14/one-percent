import { releaseCheck } from './releaseCheck';

const CHANGELOG = `# Changelog

## [Unreleased]

## [0.2.0] — 2026-12-20

### Added

- App instalável.

## [0.1.0] — 2026-11-16

Primeira versão.
`;

const input = {
  tag: 'v0.2.0',
  appJsonVersion: '0.2.0',
  packageVersion: '0.2.0',
  changelog: CHANGELOG,
};

test('fails_when_tag_differs_from_app_json', () => {
  expect(() => releaseCheck({ ...input, appJsonVersion: '0.1.0' })).toThrow(/app\.json.*0\.1\.0/);
});

test('fails_when_tag_differs_from_package_json', () => {
  expect(() => releaseCheck({ ...input, packageVersion: '0.1.0' })).toThrow(
    /package\.json.*0\.1\.0/,
  );
});

test('fails_when_changelog_section_is_missing', () => {
  expect(() =>
    releaseCheck({ ...input, tag: 'v0.3.0', appJsonVersion: '0.3.0', packageVersion: '0.3.0' }),
  ).toThrow(/CHANGELOG.*0\.3\.0/);
});

test('fails_when_changelog_section_is_empty', () => {
  expect(() => releaseCheck({ ...input, changelog: '## [0.2.0] — 2026-12-20\n\n' })).toThrow(
    /CHANGELOG/,
  );
});

test('rejects_a_tag_that_is_not_a_version', () => {
  expect(() => releaseCheck({ ...input, tag: '0.2.0' })).toThrow(/vX\.Y\.Z/);
});

test('returns_changelog_section_when_all_match', () => {
  expect(releaseCheck(input)).toBe('### Added\n\n- App instalável.');
});

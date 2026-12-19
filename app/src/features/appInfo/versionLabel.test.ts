import { versionLabel } from './versionLabel';

test('shows_only_version_without_update', () => {
  expect(versionLabel({ version: '0.2.0', updateId: null })).toBe('Versão 0.2.0');
});

test('shows_short_update_id_when_applied', () => {
  expect(versionLabel({ version: '0.2.0', updateId: 'a1b2c3d4-e5f6-7890-abcd-ef1234567890' })).toBe(
    'Versão 0.2.0 · correção a1b2c3d4',
  );
});

import appJson from '../../../app.json';
import easJson from '../../../eas.json';

const { expo } = appJson;

test('uses_fingerprint_runtime', () => {
  expect(expo.runtimeVersion).toEqual({ policy: 'fingerprint' });
});

test('update_check_does_not_delay_launch', () => {
  expect(expo.updates.checkAutomatically).toBe('ON_LOAD');
  expect(expo.updates.fallbackToCacheTimeout).toBe(0);
});

test('backup_is_disabled', () => {
  expect(expo.android.allowBackup).toBe(false);
});

test('keeps_package_identity', () => {
  expect(expo.android.package).toBe('dev.onepercent.app');
  expect(expo.slug).toBe('one-percent');
  expect(expo.scheme).toBe('onepercent');
});

test('production_profile_builds_apk_on_production_channel', () => {
  const production = easJson.build.production;
  expect(production.android.buildType).toBe('apk');
  expect(production.channel).toBe('production');
  expect(easJson.cli.appVersionSource).toBe('remote');
  expect(production.autoIncrement).toBe(true);
});

const TEMPLATE_ADAPTIVE_BACKGROUND = '#E6F4FE';

test('uses_project_icons_not_template_assets', () => {
  const adaptive = expo.android.adaptiveIcon;
  expect(adaptive.backgroundColor).not.toBe(TEMPLATE_ADAPTIVE_BACKGROUND);
  const notifications = expo.plugins.find(
    (plugin) => Array.isArray(plugin) && plugin[0] === 'expo-notifications',
  );
  const options = (notifications as [string, { icon: string; color: string }]).at(1) as {
    icon: string;
    color: string;
  };
  const files = [
    expo.icon,
    adaptive.foregroundImage,
    adaptive.backgroundImage,
    adaptive.monochromeImage,
    options.icon,
  ];
  // Cada `require` falha se o arquivo não existir.
  expect(files.sort()).toEqual(
    [
      './assets/icon.png',
      './assets/android-icon-foreground.png',
      './assets/android-icon-background.png',
      './assets/android-icon-monochrome.png',
      './assets/notification-icon.png',
    ].sort(),
  );
  [
    require('../../../assets/icon.png'),
    require('../../../assets/android-icon-foreground.png'),
    require('../../../assets/android-icon-background.png'),
    require('../../../assets/android-icon-monochrome.png'),
    require('../../../assets/notification-icon.png'),
  ].forEach((asset) => expect(asset).toBeDefined());
  expect(options.color).toMatch(/^#[0-9A-Fa-f]{6}$/);
});

test('splash_has_light_and_dark_variants', () => {
  const splash = expo.plugins.find(
    (plugin) => Array.isArray(plugin) && plugin[0] === 'expo-splash-screen',
  ) as [
    string,
    { image: string; backgroundColor: string; dark: { image: string; backgroundColor: string } },
  ];
  const options = splash[1];

  expect(options.image).toBe('./assets/splash-icon.png');
  expect(options.dark.image).toBe('./assets/splash-icon-dark.png');
  expect(options.backgroundColor).toBe('#FFFFFF');
  expect(options.dark.backgroundColor).toBe('#0F1115');
  expect(require('../../../assets/splash-icon.png')).toBeDefined();
  expect(require('../../../assets/splash-icon-dark.png')).toBeDefined();
});

test('updates_come_from_the_linked_expo_project', () => {
  expect(expo.updates.url).toBe(`https://u.expo.dev/${expo.extra.eas.projectId}`);
});

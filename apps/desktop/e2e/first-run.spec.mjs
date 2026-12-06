// SPDX-License-Identifier: AGPL-3.0-or-later
import { test, expect, _electron as electron } from '@playwright/test';
import path from 'node:path';
import fs from 'node:fs';

test('first-run chooser shows Local, Remote, SSH', async () => {
  const appDir = path.resolve(import.meta.dirname, '..');
  const main = path.join(appDir, 'main.cjs');
  if (!fs.existsSync(main)) test.skip(true, 'desktop main.cjs not found');
  const electronApp = await electron.launch({ args: [main], env: { ...process.env, EZCHAIN_DESKTOP_TEST: '1' } });
  try {
    const window = await electronApp.firstWindow();
    await window.waitForLoadState('domcontentloaded');
    await expect(window.getByText('Local')).toBeVisible();
    await expect(window.getByText('Remote')).toBeVisible();
    await expect(window.getByText('SSH')).toBeVisible();
  } finally {
    await electronApp.close();
  }
});

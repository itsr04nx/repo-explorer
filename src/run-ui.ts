/**
 * Local getTheme shim for @firm/run-ui (vite/tsconfig alias target).
 *
 * Blocked on run-ui packaging: at the pinned commit
 * (github:itsr04nx/run-ui#7e2c7bf) its package.json "files" whitelist
 * excludes src/ and dist/ is not tracked in git, so the npm git tarball
 * contains neither src/index.ts nor dist/ and
 * `import { getTheme } from '@firm/run-ui'` cannot resolve (same issue
 * noted in jobs/db-explorer). This replicates run-ui src/theme.ts
 * getTheme() exactly: rui_theme cookie > localStorage rui-theme >
 * prefers-color-scheme. TODO: delete this file and point the alias back
 * to node_modules/@firm/run-ui once run-ui ships src/ or dist/.
 */
export type RunUITheme = 'dark' | 'light';

export function getTheme(): RunUITheme {
  try {
    const m = document.cookie.match(/(?:^|;\s*)rui_theme=(dark|light)(?:;|$)/);
    const v = m ? m[1] : localStorage.getItem('rui-theme');
    if (v === 'dark' || v === 'light') return v;
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

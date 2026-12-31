import { useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { getTheme } from '@firm/run-ui';

/**
 * React enhancement entry for the server-rendered pages.
 *
 * Deliberately invisible: it renders null into a hidden host and only
 * re-applies the theme that the pre-paint script in page_shell and the
 * legacy static/app.js already applied, using @firm/run-ui getTheme()
 * (rui_theme cookie > localStorage rui-theme > prefers-color-scheme,
 * the same precedence). app.js runs first and persists rui-theme/cookie,
 * so getTheme() here resolves to the already-applied theme and nothing
 * on screen changes. This is the mount point from which individual
 * server-rendered views can be extracted to React per-route later.
 */
function Enhance() {
  useEffect(() => {
    const theme = getTheme();
    const el = document.documentElement;
    if (el.getAttribute('data-theme') !== theme) {
      el.setAttribute('data-theme', theme);
    }
    el.style.colorScheme = theme;
  }, []);
  return null;
}

if (!document.getElementById('repo-explorer-enhance')) {
  const host = document.createElement('div');
  host.id = 'repo-explorer-enhance';
  host.hidden = true;
  host.setAttribute('aria-hidden', 'true');
  document.body.appendChild(host);
  // No StrictMode: the theme effect must run exactly once.
  createRoot(host).render(<Enhance />);
}

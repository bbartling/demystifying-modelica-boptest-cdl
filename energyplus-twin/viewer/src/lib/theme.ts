export type ThemeMode = 'light' | 'dark';

const KEY = 'twin_theme';

export function loadTheme(): ThemeMode {
  try {
    const t = localStorage.getItem(KEY);
    if (t === 'light' || t === 'dark') return t;
  } catch {
    /* private window */
  }
  return 'dark';
}

export function saveTheme(mode: ThemeMode): void {
  try {
    localStorage.setItem(KEY, mode);
  } catch {
    /* ignore */
  }
}

export function applyTheme(mode: ThemeMode, el: HTMLElement = document.documentElement): void {
  el.setAttribute('data-theme', mode);
}
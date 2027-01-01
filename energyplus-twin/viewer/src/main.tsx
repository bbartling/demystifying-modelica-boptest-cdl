import { lazy, StrictMode, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import './theme.css';
import { pageFor } from './lib/page';
import { applyTheme, loadTheme } from './lib/theme';

applyTheme(loadTheme());

// Two pages share the house: the EnergyPlus twin (Lesson 14 server) and the BOPTEST twin (Lessons 5, 9 and 10).
const backend = document.querySelector('meta[name="twin-backend"]')?.getAttribute('content') || 'flask';
const Page = new URLSearchParams(location.search).has('lab') ? lazy(() => import('./lab/Lab'))
  : __TWIN_READ_ONLY__ || pageFor(location.search, backend) === 'twin' ? lazy(() => import('./TwinApp')) : lazy(() => import('./App'));

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Suspense fallback={null}>
      <Page />
    </Suspense>
  </StrictMode>,
);

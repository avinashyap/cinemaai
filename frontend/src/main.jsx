import React from 'react';
import { createRoot } from 'react-dom/client';
import AtlasOS from './AtlasOS.jsx';
import './styles.css';
import './mission-control.css';

// The floating Mission Control panel was removed: it reported the same facts as
// the right-hand contextual panel (selected specialists, reasoning, progress) in
// a second window. That content now feeds the existing panel's reasoning stream,
// so there is one place to look instead of two. mission-control.css is retained
// for the line-in animation the stream still uses.
createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AtlasOS />
  </React.StrictMode>
);

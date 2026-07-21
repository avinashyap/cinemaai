import React from 'react';
import { createRoot } from 'react-dom/client';
import AtlasOS from './AtlasOS.jsx';
import DeliverablePresentation from './DeliverablePresentation.jsx';
import './styles.css';
import './mission-control.css';

// DeliverablePresentation is a sibling overlay, mounted alongside AtlasOS rather
// than inside it. It subscribes to the orchestration bus on its own and appears
// only when Atlas produces a real creative deliverable, so the existing
// component tree is untouched.
createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AtlasOS />
    <DeliverablePresentation />
  </React.StrictMode>
);

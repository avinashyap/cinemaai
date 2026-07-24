import React from 'react';
import { createRoot } from 'react-dom/client';
import AtlasOS from './AtlasOS.jsx';
import DeliverablePresentation from './DeliverablePresentation.jsx';
import ProjectWorkspace from './ProjectWorkspace.jsx';
import './styles.css';
import './mission-control.css';

// DeliverablePresentation and ProjectWorkspace are sibling overlays, mounted
// alongside AtlasOS rather than inside it. Each subscribes to the
// orchestration bus on its own and appears only when its own event fires, so
// the existing component tree is untouched. ProjectWorkspace is the Phase 6
// foreground: the galaxy (AtlasOS) remains the living background behind it.
createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AtlasOS />
    <DeliverablePresentation />
    <ProjectWorkspace />
  </React.StrictMode>
);

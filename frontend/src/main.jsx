import React from 'react';
import { createRoot } from 'react-dom/client';
import AtlasOS from './AtlasOS.jsx';
import MissionControl from './MissionControl.jsx';
import './styles.css';
import './mission-control.css';

// MissionControl is mounted as a SIBLING of AtlasOS, never inside it. It is a
// fixed-position overlay that subscribes to the orchestration event stream on
// its own, so the entire existing component tree stays untouched — adding or
// removing the panel changes nothing about how AtlasOS renders.
createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AtlasOS />
    <MissionControl />
  </React.StrictMode>
);

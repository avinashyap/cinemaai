import React from 'react';
import { createRoot } from 'react-dom/client';
import AtlasOS from './AtlasOS.jsx';
import './styles.css';

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AtlasOS />
  </React.StrictMode>
);

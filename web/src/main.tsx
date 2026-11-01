import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import '@xyflow/react/dist/style.css';
import './styles.css';
import './workspace.css';
import './research.css';
import './launch.css';

createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>);

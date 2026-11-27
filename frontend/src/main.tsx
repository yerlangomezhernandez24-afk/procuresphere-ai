import React from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter'
import '@xyflow/react/dist/style.css'
import './styles.css'
import './enterprise/styles.css'
import { App } from './App'

createRoot(document.getElementById('root')!).render(
  <React.StrictMode><App /></React.StrictMode>,
)


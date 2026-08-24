import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'

// Note: StrictMode is intentionally omitted — R3F v9's event system
// crashes on double-mount (known issue with React 19 StrictMode).
createRoot(document.getElementById('root')).render(<App />)

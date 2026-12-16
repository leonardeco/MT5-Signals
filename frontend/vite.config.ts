import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { mockApi } from './dev/mock-api.ts'

// Puertos propios: 5173/8000 los usan otros proyectos de este PC.
// strictPort: si el puerto está ocupado Vite falla en vez de saltar a otro que el motor no acepta.
export default defineConfig({
  plugins: [react(), mockApi()],  // mockApi solo actúa con `npm run dev` (datos de ejemplo para diseñar)
  server: { port: 5180, strictPort: true },
  preview: { port: 4180, strictPort: true },
})

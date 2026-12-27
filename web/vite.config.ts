import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { NAME } from './src/generated/core.ts'

export default defineConfig({
  plugins: [react(), { name: 'product-name', transformIndexHtml: (html) => html.replaceAll('%NAME%', NAME) }],
  build: {
    assetsInlineLimit: 0, // the service lets the browser load files only, never data: addresses
    modulePreload: { polyfill: false },
  },
})

/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        desk: {
          bg: '#0B0E14',
          card: '#131822',
          border: '#1E2636',
          hover: '#1B2230',
          text: '#F1F5F9',
          muted: '#94A3B8',
          subtle: '#64748B',
        }
      }
    },
  },
  plugins: [],
}

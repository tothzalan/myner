/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#FAF8F4',
        surface: '#FFFFFF',
        ink: {
          DEFAULT: '#1F2A24',
          soft: '#4B5851',
          mute: '#8A958F',
          faint: '#B9C1BB',
        },
        sage: {
          50: '#F2F6F1',
          100: '#E3EBE1',
          200: '#C7D7C5',
          300: '#A3BFA1',
          400: '#7EA47E',
          500: '#5F8A62',
          600: '#4C7150',
          700: '#3D5A41',
          800: '#2F4433',
          900: '#223026',
        },
        clay: {
          50: '#FBF7EE',
          100: '#F5ECD9',
          200: '#EBD8AE',
          300: '#DFBF7D',
          400: '#D2A455',
          500: '#C08D3C',
          600: '#A06F2F',
          700: '#7C5427',
          800: '#5C3F20',
          900: '#3F2C17',
        },
        clayred: {
          100: '#F6E4E0',
          300: '#DFA99D',
          500: '#B96A58',
          700: '#8A4A3C',
        },
        line: '#EAE6DE',
      },
      fontFamily: {
        sans: ['-apple-system', 'BlinkMacSystemFont', 'SF Pro Text', 'Segoe UI', 'Inter', 'sans-serif'],
        serif: ['New York', 'Georgia', 'serif'],
      },
      boxShadow: {
        card: '0 1px 2px rgba(31,42,36,0.05), 0 4px 12px rgba(31,42,36,0.05)',
        raise: '0 2px 4px rgba(31,42,36,0.07), 0 10px 28px rgba(31,42,36,0.09)',
      },
      keyframes: {
        fadeUp: {
          '0%': { opacity: '0', transform: 'translateY(8px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
      animation: {
        fadeUp: 'fadeUp 0.35s ease-out both',
      },
    },
  },
  plugins: [],
};

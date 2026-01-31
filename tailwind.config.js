/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['./templates/**/*.html'],
  safelist: [
    'bg-twitter',
    'text-twitter',
    'border-twitter',
    'hover:bg-twitter',
    'hover:text-twitter',
    'focus:border-twitter',
    'focus:ring-twitter',
  ],
  theme: {
    extend: {
      colors: {
        twitter: '#1DA1F2',
      },
    },
  },
  plugins: [],
};

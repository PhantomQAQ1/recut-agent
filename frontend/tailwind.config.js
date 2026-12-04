/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{vue,js,ts,jsx,tsx}'],
  // 显式声明断点，与 style.css 里既有的 720 / 1150 / 1600 对齐：
  // 默认的 2xl=1536px 与 CSS 的 1600px 不一致，会让 Tailwind 类与手写媒体查询错位。
  theme: {
    screens: {
      sm: '640px',
      md: '768px',
      lg: '1024px',
      xl: '1280px',
      '2xl': '1600px',
    },
    extend: { fontFamily: { sans: ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'] } },
  },
  plugins: [],
}

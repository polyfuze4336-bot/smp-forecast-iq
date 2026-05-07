import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  darkMode: "class",
  theme: {
    extend: {
      // Apple-inspired design system
      fontFamily: {
        sans: [
          "-apple-system",
          "BlinkMacSystemFont",
          "SF Pro Display",
          "SF Pro Text",
          "Inter",
          "Helvetica Neue",
          "sans-serif",
        ],
        mono: ["SF Mono", "JetBrains Mono", "Menlo", "Monaco", "monospace"],
      },
      colors: {
        // Apple-inspired palette
        brand: {
          50: "#f0f7ff",
          100: "#e0effe",
          200: "#bae0fd",
          300: "#7dc8fb",
          400: "#38aaf6",
          500: "#0e8fe7",  // Primary blue — iOS blue
          600: "#0070c9",  // Apple blue
          700: "#0058a0",
          800: "#054a82",
          900: "#093d6c",
          950: "#062549",
        },
        surface: {
          DEFAULT: "#f5f5f7",     // Apple light gray
          dark: "#1c1c1e",        // Apple dark background
          card: "#ffffff",
          "card-dark": "#2c2c2e",
          muted: "#f2f2f7",
          "muted-dark": "#3a3a3c",
        },
        label: {
          primary: "#1d1d1f",     // Apple primary text
          secondary: "#6e6e73",   // Apple secondary text
          tertiary: "#aeaeb2",
          "primary-dark": "#f5f5f7",
          "secondary-dark": "#aeaeb2",
        },
        separator: "#d2d2d7",
        // Energy price signal colors
        price: {
          low: "#30d158",     // Green — favorable price
          mid: "#ffd60a",     // Yellow — moderate
          high: "#ff453a",    // Red — high price alert
          forecast: "#0e8fe7", // Blue — forecast line
          actual: "#64d2ff",  // Cyan — actual price
          baseline: "#98989d", // Gray — baseline
        },
      },
      borderRadius: {
        "xl": "12px",
        "2xl": "16px",
        "3xl": "20px",
        "4xl": "24px",
      },
      boxShadow: {
        "card": "0 2px 8px rgba(0, 0, 0, 0.08)",
        "card-hover": "0 8px 24px rgba(0, 0, 0, 0.12)",
        "floating": "0 16px 48px rgba(0, 0, 0, 0.18)",
        "inner-top": "inset 0 1px 0 rgba(255, 255, 255, 0.12)",
      },
      backdropBlur: {
        "xs": "4px",
        "md": "12px",
        "xl": "24px",
      },
      animation: {
        "fade-in": "fadeIn 0.3s ease-out",
        "slide-up": "slideUp 0.4s cubic-bezier(0.16, 1, 0.3, 1)",
        "pulse-soft": "pulseSoft 2s ease-in-out infinite",
      },
      keyframes: {
        fadeIn: {
          from: { opacity: "0" },
          to: { opacity: "1" },
        },
        slideUp: {
          from: { opacity: "0", transform: "translateY(12px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        pulseSoft: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.6" },
        },
      },
    },
  },
  plugins: [],
};

export default config;

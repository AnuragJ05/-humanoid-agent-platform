/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        hap: {
          bg:        "#121214",
          panel:     "#1c1c1f",
          panel2:    "#252528",
          border:    "rgba(243, 112, 33, 0.22)",
          purple:    "#F37021",
          purpleHi:  "#ff9356",
          neon:      "#ffb38a",
          mint:      "#94a3b8",
          ink:       "#58595B",
          danger:    "#ef4444",
          warning:   "#f59e0b",
          success:   "#22c55e",
        },
      },
      backgroundImage: {
        "hap-gradient": "linear-gradient(135deg, #2a1810 0%, #121214 55%, #181416 100%)",
        "hap-glow":
          "radial-gradient(circle at 28% 18%, rgba(243,112,33,0.28) 0%, transparent 58%), radial-gradient(circle at 82% 78%, rgba(148,163,184,0.12) 0%, transparent 55%)",
      },
      boxShadow: {
        "hap-glow": "0 0 28px rgba(243, 112, 33, 0.38)",
        "hap-card": "0 10px 40px -10px rgba(0,0,0,0.55)",
      },
      backdropBlur: {
        glass: "12px",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};

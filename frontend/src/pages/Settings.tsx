export function Settings() {
  return (
    <div className="glass rounded-2xl p-5 max-w-2xl space-y-4">
      <div className="font-medium">Settings</div>
      {[
        { label: "LLM provider",   value: "openai" },
        { label: "Voice provider", value: "coqui-local" },
        { label: "Wake word",      value: "Hey HumynX" },
        { label: "Default mode",   value: "assisted" },
        { label: "Theme",          value: "dark · purple" },
      ].map(({ label, value }) => (
        <div key={label} className="flex items-center justify-between border-b border-white/5 py-2 text-sm">
          <span className="text-white/60">{label}</span>
          <span className="text-white">{value}</span>
        </div>
      ))}
    </div>
  );
}

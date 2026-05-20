export function SecurityCenter() {
  return (
    <div className="space-y-4">
      <div className="glass rounded-2xl p-5">
        <div className="font-medium mb-2">Risk thresholds</div>
        <div className="grid grid-cols-3 gap-4 text-sm">
          {[
            { label: "Auto execute up to",   v: "9 (safe)" },
            { label: "Approval required at", v: "10 (caution+)" },
            { label: "Two-person approval",  v: "70 (irreversible+prod)" },
          ].map(({ label, v }) => (
            <div key={label} className="bg-white/5 rounded-xl p-4 border border-white/10">
              <div className="text-[11px] uppercase tracking-wider text-white/50">{label}</div>
              <div className="text-lg font-semibold mt-1">{v}</div>
            </div>
          ))}
        </div>
      </div>
      <div className="glass rounded-2xl p-5">
        <div className="font-medium mb-3">Recent classifications</div>
        <div className="font-mono text-xs space-y-1 text-white/70">
          <div>execution:k8s.read           → safe  (0)</div>
          <div>execution:git.write:non-main → caution (18)</div>
          <div>execution:k8s.delete:prod    → irreversible (92) <span className="text-hap-warning">2-person</span></div>
          <div>connector:slack.send         → safe  (5)</div>
        </div>
      </div>
    </div>
  );
}

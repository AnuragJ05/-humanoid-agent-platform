export function Login() {
  return (
    <div className="flex-1 grid place-items-center p-6">
      <div className="glass rounded-2xl p-8 w-full max-w-sm text-center">
        <div className="text-lg font-semibold text-white leading-tight">
          Humanoid AI Operating Agent
        </div>
        <div className="text-xs text-white/55 mt-2">Sign in to continue</div>
        <button
          type="button"
          className="mt-6 w-full py-2.5 rounded-lg bg-hap-purple/25 border border-hap-purple/50 hover:bg-hap-purple/35 text-white font-medium transition-colors"
        >
          Sign in with SSO
        </button>
      </div>
    </div>
  );
}

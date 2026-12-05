import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import Button from "./ui/Button";
import { LoadingState, Notice } from "./ui/states";

type SessionState = { required: boolean; authenticated: boolean };

/**
 * Shows the password screen when the server has APP_PASSWORD set and this browser has no session;
 * otherwise renders the app. The server enforces the login on every /api route; this only decides
 * what to show.
 */
export default function LoginGate({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SessionState | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/auth/session")
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.json();
      })
      .then(setSession)
      .catch(() => setLoadError(true));
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      if (res.ok) {
        // Ask again rather than assume: a Secure cookie is dropped over plain http.
        const now: SessionState = await fetch("/api/auth/session").then((r) => r.json());
        if (now.authenticated) setSession(now);
        else setError("Signed in, but the browser refused the session cookie. Open the app over https.");
      } else {
        setError(res.status === 401 ? "Wrong password." : `Sign-in failed (${res.status}).`);
      }
    } catch {
      setError("Could not reach the server.");
    } finally {
      setSubmitting(false);
    }
  }

  if (session?.authenticated) return <>{children}</>;

  return (
    <div className="flex h-dvh bg-gray-950 text-gray-100 items-center justify-center px-6">
      {loadError ? (
        <Notice tone="error">Could not reach the Strides AI server.</Notice>
      ) : !session ? (
        <LoadingState />
      ) : (
        <form onSubmit={submit} className="w-full max-w-xs space-y-4">
          <h1 className="text-lg font-bold">Strides AI</h1>
          <label className="block text-sm text-gray-400">
            Password
            <input
              type="password"
              autoComplete="current-password"
              autoFocus
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-md bg-gray-900 border border-gray-700 px-3 py-2 text-sm text-gray-100"
            />
          </label>
          {error && <p className="text-sm text-red-400">{error}</p>}
          <Button type="submit" loading={submitting} disabled={!password} className="w-full">
            Sign in
          </Button>
        </form>
      )}
    </div>
  );
}

/** Settings' sign-out, shown only when the server asks for a password. */
export function SignOutSection() {
  const [required, setRequired] = useState(false);
  useEffect(() => {
    fetch("/api/auth/session")
      .then((r) => (r.ok ? r.json() : null))
      .then((s: SessionState | null) => setRequired(!!s?.required))
      .catch(() => {});
  }, []);
  if (!required) return null;

  async function signOut() {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    window.location.reload();
  }

  return (
    <section>
      <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-500 mb-3">Session</h3>
      <Button variant="ghost" onClick={signOut}>
        Sign out
      </Button>
    </section>
  );
}

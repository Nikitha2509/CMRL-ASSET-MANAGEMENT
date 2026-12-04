import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, Eye, EyeOff, Lock, TrainFront, User } from "lucide-react";
import { getApiErrorMessage } from "@/api/client";
import { Button, Input } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      await login(username, password);
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(getApiErrorMessage(err, "Incorrect username or password. Please try again."));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-[#0A192F] lg:flex-row">
      {/* Left Branding Panel */}
      <div className="relative flex flex-1 flex-col justify-between overflow-hidden p-8 text-white sm:p-12">
        <div className="relative z-10 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-[#0066B3] to-[#009E49] shadow-lg">
            <TrainFront className="h-6 w-6 text-white" />
          </div>
          <div>
            <p className="text-sm font-bold tracking-wide text-sky-300">Chennai Metro Rail Limited</p>
            <p className="text-xs text-slate-300">Nandanam Head Office • IT Department</p>
          </div>
        </div>

        <div className="relative z-10 my-10 max-w-lg">
          <h1 className="text-3xl font-bold tracking-tight text-white sm:text-4xl">
            CMRL IT Asset Portal
          </h1>
          <p className="mt-4 text-base leading-relaxed text-slate-300">
            Track laptops, staff assignments, spare stock, QR labels, and repairs across Nandanam HQ and Depot in one simple place.
          </p>

          <div className="mt-8 grid grid-cols-3 gap-4 border-t border-white/10 pt-6">
            <div>
              <p className="text-base font-bold text-[#38BDF8]">Asset Register</p>
              <p className="mt-0.5 text-xs text-slate-400">Laptops &amp; peripherals</p>
            </div>
            <div>
              <p className="text-base font-bold text-[#34D399]">Quick QR Scan</p>
              <p className="mt-0.5 text-xs text-slate-400">Instant device lookup</p>
            </div>
            <div>
              <p className="text-base font-bold text-white">Store &amp; Repairs</p>
              <p className="mt-0.5 text-xs text-slate-400">Stock &amp; issue tracking</p>
            </div>
          </div>
        </div>

        <p className="relative z-10 text-xs text-slate-400">
          Chennai Metro Rail Limited • IT Asset Management
        </p>
      </div>

      {/* Right Authentication Form */}
      <div className="flex w-full items-center justify-center bg-white p-6 dark:bg-slate-900 sm:p-12 lg:w-[460px]">
        <div className="w-full max-w-sm">
          <div className="mb-6 flex h-1.5 w-16 overflow-hidden rounded-full">
            <div className="w-1/2 bg-[#0066B3]" />
            <div className="w-1/2 bg-[#009E49]" />
          </div>
          <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-100">Sign in</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Use your CMRL ITAM account to continue.
          </p>

          {error && (
            <div className="mt-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <div>
              <label className="mb-1.5 block text-xs font-semibold text-slate-700 dark:text-slate-300">
                Username or Email
              </label>
              <div className="relative">
                <User className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <Input
                  type="text"
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="e.g. admin"
                  className="pl-9"
                  autoComplete="username"
                />
              </div>
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-semibold text-slate-700 dark:text-slate-300">
                Password
              </label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <Input
                  type={showPassword ? "text" : "password"}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter password"
                  className="pl-9 pr-10"
                  autoComplete="current-password"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute right-2.5 top-2 rounded p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            <Button type="submit" disabled={submitting} className="w-full" size="lg">
              {submitting ? "Signing in..." : "Sign In"}
            </Button>
          </form>

          <p className="mt-6 text-center text-xs text-slate-400">
            Authorized CMRL staff only. Contact IT Helpdesk for access.
          </p>
        </div>
      </div>
    </div>
  );
}

import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import axios from "axios";
import { AlertCircle, Eye, EyeOff, KeyRound, Lock, ShieldCheck, TrainFront, User } from "lucide-react";
import { getApiErrorMessage } from "@/api/client";
import { Button, Input } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { cn } from "@/lib/utils";

type RoleTabId = "USER" | "STORE_KEEPER" | "TECHNICIAN" | "ADMIN";

interface RoleTab {
  id: RoleTabId;
  label: string;
  description: string;
}

const ROLE_TABS: RoleTab[] = [
  { id: "USER", label: "User", description: "Viewer & executive read-only access" },
  { id: "STORE_KEEPER", label: "Store Keeper", description: "2F Central IT Store & movements" },
  { id: "TECHNICIAN", label: "Technician", description: "Fault tickets, repairs & service logs" },
  { id: "ADMIN", label: "Admin", description: "Full system control & approvals" },
];

const REMEMBER_USER_KEY = "cmrl_itam_remember_username";
const REMEMBER_TAB_KEY = "cmrl_itam_remember_tab";

export function LoginPage() {
  const { login, user } = useAuth();
  const navigate = useNavigate();

  const [selectedRole, setSelectedRole] = useState<RoleTabId>(() => {
    const saved = localStorage.getItem(REMEMBER_TAB_KEY) as RoleTabId | null;
    return saved && ROLE_TABS.some((t) => t.id === saved) ? saved : "USER";
  });
  const [username, setUsername] = useState(() => localStorage.getItem(REMEMBER_USER_KEY) || "");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(() => !!localStorage.getItem(REMEMBER_USER_KEY));
  const [otpCode, setOtpCode] = useState("");
  const [mfaRequired, setMfaRequired] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (user) {
      navigate("/dashboard", { replace: true });
    }
  }, [user, navigate]);

  const activeTab = ROLE_TABS.find((t) => t.id === selectedRole) || ROLE_TABS[0];

  const handleTabSelect = (roleId: RoleTabId) => {
    setSelectedRole(roleId);
    setError("");
    setMfaRequired(false);
    setOtpCode("");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const loggedIn = await login(username, password, selectedRole, rememberMe, otpCode.trim() || undefined);
      if (rememberMe) {
        localStorage.setItem(REMEMBER_USER_KEY, username.trim());
        localStorage.setItem(REMEMBER_TAB_KEY, selectedRole);
      } else {
        localStorage.removeItem(REMEMBER_USER_KEY);
        localStorage.removeItem(REMEMBER_TAB_KEY);
      }
      navigate(loggedIn.must_change_password ? "/settings" : "/dashboard", { replace: true });
    } catch (err) {
      if (axios.isAxiosError(err) && err.response?.headers?.["x-mfa-required"] === "true") {
        setMfaRequired(true);
      }
      setError(getApiErrorMessage(err, "Incorrect username or password. Please try again."));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-gradient-to-br from-slate-50 via-sky-50/70 to-blue-100/50 px-4 py-8 dark:from-slate-950 dark:via-[#0A192F] dark:to-slate-900">
      {/* Centered Single Login Card */}
      <div className="w-full max-w-[460px] overflow-hidden rounded-2xl border border-slate-200/90 bg-white shadow-xl shadow-slate-200/60 dark:border-slate-800 dark:bg-slate-900 dark:shadow-black/40">
        {/* Top Accent Strip */}
        <div className="flex h-1.5 w-full">
          <div className="w-1/2 bg-[#0066B3]" />
          <div className="w-1/2 bg-[#009E49]" />
        </div>

        {/* Header Branding */}
        <div className="px-6 pt-7 pb-5 text-center sm:px-8">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-xl bg-gradient-to-br from-[#0066B3] to-[#004e8a] text-white shadow-md shadow-[#0066B3]/25">
            <TrainFront className="h-6 w-6" />
          </div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-slate-100 sm:text-2xl">
            CMRL ITAM Login
          </h1>
          <p className="mt-1 text-xs font-medium text-slate-500 dark:text-slate-400">
            CMRL Nandanam HQ Asset Management Portal
          </p>
        </div>

        {/* Four Horizontal Role-Selection Tabs */}
        <div
          role="tablist"
          aria-label="Login role selection"
          className="grid grid-cols-4 border-b border-slate-200 px-3 dark:border-slate-800 sm:px-6"
        >
          {ROLE_TABS.map((tab) => {
            const isActive = selectedRole === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => handleTabSelect(tab.id)}
                className={cn(
                  "border-b-2 px-1 py-2.5 text-center text-[11px] font-medium transition-colors whitespace-nowrap focus:outline-none sm:px-2 sm:text-xs",
                  isActive
                    ? "border-[#0066B3] font-semibold text-[#0066B3] dark:border-sky-400 dark:text-sky-400"
                    : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                )}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* Form Body */}
        <div className="px-6 py-6 sm:px-8">
          <div className="mb-5">
            <h2 className="text-lg font-bold text-slate-900 dark:text-slate-100">Welcome Back</h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              Sign in as <span className="font-semibold text-[#0066B3] dark:text-sky-400">{activeTab.label}</span> —{" "}
              {activeTab.description}
            </p>
          </div>

          {error && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label
                htmlFor="login-username"
                className="mb-1.5 block text-xs font-semibold text-slate-700 dark:text-slate-300"
              >
                Username or Email
              </label>
              <div className="relative">
                <User className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <Input
                  id="login-username"
                  type="text"
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="Enter your username or email"
                  className="h-10 pl-9"
                  autoComplete="username"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="login-password"
                className="mb-1.5 block text-xs font-semibold text-slate-700 dark:text-slate-300"
              >
                Password
              </label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-400" />
                <Input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  className="h-10 pl-9 pr-10"
                  autoComplete="current-password"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute right-2.5 top-2.5 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            {mfaRequired && (
              <div>
                <label
                  htmlFor="login-otp"
                  className="mb-1.5 block text-xs font-semibold text-slate-700 dark:text-slate-300"
                >
                  Authenticator Code (6 digits)
                </label>
                <div className="relative">
                  <KeyRound className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-400" />
                  <Input
                    id="login-otp"
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    required
                    value={otpCode}
                    onChange={(e) => setOtpCode(e.target.value)}
                    placeholder="Enter 6-digit MFA code"
                    className="h-10 pl-9 font-mono tracking-widest"
                    autoComplete="one-time-code"
                  />
                </div>
              </div>
            )}

            <div className="flex items-center justify-between">
              <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
                <input
                  type="checkbox"
                  checked={rememberMe}
                  onChange={(e) => setRememberMe(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-[#0066B3] focus:ring-[#0066B3]"
                />
                Remember me
              </label>
              <span className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-400">
                <ShieldCheck className="h-3.5 w-3.5 text-[#0066B3]" /> JWT + RBAC
              </span>
            </div>

            <Button type="submit" disabled={submitting} className="h-10 w-full text-sm font-semibold">
              {submitting ? "Authenticating..." : `Login as ${activeTab.label}`}
            </Button>
          </form>

          {/* Terms of Service Section */}
          <div className="mt-6 border-t border-slate-100 pt-4 text-center dark:border-slate-800">
            <p className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">Terms of Service</p>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              By signing in, you agree to CMRL Nandanam HQ ITAM security &amp; audit policies. All login attempts and
              asset actions are logged. Internal enterprise prototype with fictional demo data.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

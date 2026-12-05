import { useEffect, useState } from "react";
import { BellRing, CheckCircle2, Database, KeyRound, LogOut, RefreshCw, Save, ShieldCheck, Trash2 } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { api, getApiErrorMessage } from "@/api/client";
import { Button, Card, Input, Modal, PageHeader } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { useLive } from "@/context/LiveContext";
import { cn, formatDateTime } from "@/lib/utils";
import type { SystemSetting, User } from "@/types";

interface AuditEntry {
  id: number;
  username: string;
  action: string;
  entity_type: string;
  entity_id: string;
  summary: string;
  created_at: string;
}

const SETTING_LABELS: Record<string, string> = {
  organization_name: "Organization Name",
  warranty_alert_days: "Warranty Expiry Alert (Days)",
  ticket_sla_hours_critical: "Critical Issue SLA (Hours)",
  ticket_sla_hours_standard: "Standard Issue SLA (Hours)",
  enable_email_notifications: "Email Notifications",
  enable_sms_notifications: "SMS Notifications",
};

function formatSettingTitle(key: string): string {
  return SETTING_LABELS[key] || key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function SettingsPage() {
  const { user, hasRole, applyAuthSession, refreshUser, logout } = useAuth();
  const { scanAlerts } = useLive();
  const isAdmin = hasRole("ADMIN");
  const canScan = hasRole("ADMIN", "TECHNICIAN", "STORE_KEEPER");

  const [settings, setSettings] = useState<SystemSetting[]>([]);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [auditLogs, setAuditLogs] = useState<AuditEntry[]>([]);
  const [purgeModalOpen, setPurgeModalOpen] = useState(false);
  const [purging, setPurging] = useState(false);
  const [purgeSuccess, setPurgeSuccess] = useState("");
  const [purgeErr, setPurgeErr] = useState("");
  const [dbHealth, setDbHealth] = useState<{ status: string; database: string; environment?: string } | null>(null);
  const [telemetry, setTelemetry] = useState<{
    scheduler_enabled: boolean;
    metrics: {
      uptime_seconds: number;
      total_requests: number;
      server_error_count: number;
      db_error_count: number;
      notification_failure_count: number;
      scheduler_failure_count: number;
    };
  } | null>(null);
  const [schedulerRuns, setSchedulerRuns] = useState<
    {
      id: number;
      job_name: string;
      trigger_type: string;
      status: string;
      attempt_count: number;
      alerts_generated: number;
      duration_ms: number;
      error_message?: string | null;
      started_at: string;
    }[]
  >([]);
  const [savedMsg, setSavedMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  // Account security state
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [pwMsg, setPwMsg] = useState("");
  const [pwErr, setPwErr] = useState("");
  const [mfaSetup, setMfaSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [mfaOtp, setMfaOtp] = useState("");
  const [mfaDisablePw, setMfaDisablePw] = useState("");
  const [mfaErr, setMfaErr] = useState("");
  const [mfaMsg, setMfaMsg] = useState("");

  useEffect(() => {
    api.get<{ status: string; database: string; environment?: string }>("/health").then((r) => setDbHealth(r.data));
    api.get<SystemSetting[]>("/settings").then((r) => {
      setSettings(r.data);
      const map: Record<string, string> = {};
      r.data.forEach((s) => {
        map[s.key] = s.value;
      });
      setFormValues(map);
    });
    if (isAdmin) {
      api.get<AuditEntry[]>("/settings/audit-logs").then((r) => setAuditLogs(r.data));
      api.get("/settings/telemetry").then((r) => setTelemetry(r.data)).catch(() => undefined);
      api.get("/settings/scheduler-runs").then((r) => setSchedulerRuns(r.data)).catch(() => undefined);
    }
  }, [isAdmin]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavedMsg("");
    setErrorMsg("");
    try {
      await api.put("/settings", { settings: formValues });
      setSavedMsg("System settings saved to database.");
    } catch (err) {
      setErrorMsg(getApiErrorMessage(err, "Failed to update settings"));
    }
  };

  const handleRunAlertScan = async () => {
    await scanAlerts();
    const days = formValues.warranty_alert_days || "30";
    setSavedMsg(`Full alert scanner executed (warranty ${days}d window, overdue service/tickets, spare low-stock/reorder, budget & replacement thresholds).`);
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setPwMsg("");
    setPwErr("");
    if (newPassword !== confirmPassword) {
      setPwErr("New password and confirmation do not match.");
      return;
    }
    try {
      const res = await api.post<{ access_token: string; user: User }>("/auth/change-password", {
        current_password: currentPassword,
        new_password: newPassword,
      });
      applyAuthSession(res.data.access_token, res.data.user);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPwMsg("Password updated and all previous sessions revoked.");
    } catch (err) {
      setPwErr(getApiErrorMessage(err, "Failed to update password"));
    }
  };

  const handleSetupMfa = async () => {
    setMfaErr("");
    setMfaMsg("");
    try {
      const res = await api.post<{ secret: string; otpauth_uri: string }>("/auth/mfa/setup");
      setMfaSetup(res.data);
    } catch (err) {
      setMfaErr(getApiErrorMessage(err, "Failed to initialize MFA"));
    }
  };

  const handleEnableMfa = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!mfaSetup) return;
    setMfaErr("");
    setMfaMsg("");
    try {
      await api.post("/auth/mfa/enable", { secret: mfaSetup.secret, otp_code: mfaOtp });
      await refreshUser();
      setMfaSetup(null);
      setMfaOtp("");
      setMfaMsg("Two-factor authentication (TOTP) enabled for your account.");
    } catch (err) {
      setMfaErr(getApiErrorMessage(err, "Failed to verify MFA code"));
    }
  };

  const handleDisableMfa = async (e: React.FormEvent) => {
    e.preventDefault();
    setMfaErr("");
    setMfaMsg("");
    try {
      await api.post("/auth/mfa/disable", { password: mfaDisablePw });
      await refreshUser();
      setMfaDisablePw("");
      setMfaMsg("Two-factor authentication disabled.");
    } catch (err) {
      setMfaErr(getApiErrorMessage(err, "Failed to disable MFA"));
    }
  };

  const handleLogoutAll = async () => {
    try {
      await api.post("/auth/logout-all");
    } finally {
      logout();
    }
  };

  const currentWarrantyDays = formValues.warranty_alert_days || "30";

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        subtitle="Manage organization preferences, alert thresholds, and system audit logs"
        actions={
          canScan && (
            <Button variant="outline" size="sm" onClick={handleRunAlertScan}>
              <BellRing className="h-4 w-4" /> Check Alerts Now
            </Button>
          )
        }
      />

      {savedMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs font-medium text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
          <CheckCircle2 className="h-4 w-4" /> {savedMsg}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">{errorMsg}</div>
      )}

      {user?.must_change_password && (
        <div
          role="alert"
          className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs font-medium text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200"
        >
          Your password was reset by an administrator. Please update your password below before continuing.
        </div>
      )}

      {/* Account Security & MFA */}
      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-800 dark:text-slate-100">
              <KeyRound className="h-4 w-4 text-[#0066B3]" /> My Account Security &amp; Sessions
            </h3>
            <p className="text-xs text-slate-500">
              Update your password, optionally enroll in TOTP MFA, or revoke all active JWT sessions.
            </p>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={handleLogoutAll}>
            <LogOut className="h-3.5 w-3.5" /> Sign Out All Devices
          </Button>
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <form onSubmit={handleChangePassword} className="space-y-3 rounded-xl border border-slate-200 p-4 dark:border-slate-800">
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              Change Password
            </h4>
            {pwMsg && <div className="rounded bg-emerald-50 p-2 text-xs text-emerald-700">{pwMsg}</div>}
            {pwErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{pwErr}</div>}
            <div>
              <label htmlFor="sec-cur-pw" className="mb-1 block text-xs font-medium">
                Current Password
              </label>
              <Input
                id="sec-cur-pw"
                type="password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
              />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="sec-new-pw" className="mb-1 block text-xs font-medium">
                  New Password
                </label>
                <Input
                  id="sec-new-pw"
                  type="password"
                  required
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="8+ chars, upper/lower/digit/symbol"
                />
              </div>
              <div>
                <label htmlFor="sec-conf-pw" className="mb-1 block text-xs font-medium">
                  Confirm New Password
                </label>
                <Input
                  id="sec-conf-pw"
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                />
              </div>
            </div>
            <div className="flex justify-end">
              <Button type="submit" size="sm">
                Update Password
              </Button>
            </div>
          </form>

          <div className="space-y-3 rounded-xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                Optional Two-Factor Authentication (TOTP)
              </h4>
              <span
                className={cn(
                  "rounded-full px-2 py-0.5 text-[11px] font-semibold",
                  user?.mfa_enabled
                    ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                    : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                )}
              >
                {user?.mfa_enabled ? "Enabled" : "Not Enabled"}
              </span>
            </div>
            {mfaMsg && <div className="rounded bg-emerald-50 p-2 text-xs text-emerald-700">{mfaMsg}</div>}
            {mfaErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{mfaErr}</div>}

            {!user?.mfa_enabled && !mfaSetup && (
              <div className="space-y-2 text-xs text-slate-600 dark:text-slate-400">
                <p>Add an authenticator app (Google Authenticator, Authy, etc.) as a second sign-in step.</p>
                <Button type="button" variant="outline" size="sm" onClick={handleSetupMfa}>
                  <ShieldCheck className="h-3.5 w-3.5" /> Set Up Authenticator App
                </Button>
              </div>
            )}

            {!user?.mfa_enabled && mfaSetup && (
              <form onSubmit={handleEnableMfa} className="space-y-3">
                <div className="flex flex-col items-start gap-3 sm:flex-row sm:items-center">
                  <div className="rounded-lg border bg-white p-2">
                    <QRCodeSVG value={mfaSetup.otpauth_uri} size={96} />
                  </div>
                  <div className="space-y-1 text-xs">
                    <p className="font-medium">Scan QR or enter manual secret:</p>
                    <p className="break-all rounded bg-slate-100 px-2 py-1 font-mono text-[11px] dark:bg-slate-800">
                      {mfaSetup.secret}
                    </p>
                  </div>
                </div>
                <div className="flex items-end gap-2">
                  <div className="flex-1">
                    <label htmlFor="mfa-verify-code" className="mb-1 block text-xs font-medium">
                      6-Digit Verification Code
                    </label>
                    <Input
                      id="mfa-verify-code"
                      required
                      maxLength={6}
                      value={mfaOtp}
                      onChange={(e) => setMfaOtp(e.target.value)}
                      placeholder="123456"
                      className="font-mono"
                    />
                  </div>
                  <Button type="submit" size="sm">
                    Verify &amp; Enable
                  </Button>
                </div>
              </form>
            )}

            {user?.mfa_enabled && (
              <form onSubmit={handleDisableMfa} className="space-y-2">
                <label htmlFor="mfa-disable-pw" className="block text-xs font-medium">
                  Confirm Current Password to Disable MFA
                </label>
                <div className="flex gap-2">
                  <Input
                    id="mfa-disable-pw"
                    type="password"
                    required
                    value={mfaDisablePw}
                    onChange={(e) => setMfaDisablePw(e.target.value)}
                    placeholder="Current password"
                  />
                  <Button type="submit" variant="outline" size="sm">
                    Disable MFA
                  </Button>
                </div>
              </form>
            )}
          </div>
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <div className="mb-4 rounded-xl border border-sky-200 bg-sky-50/60 p-4 dark:border-sky-900 dark:bg-sky-950/20">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#0066B3] dark:text-sky-300">
                  <ShieldCheck className="h-4 w-4" /> Warranty Warning Period (Days)
                </h4>
                <p className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-400">
                  Configure active warranty alert window (30, 60, 90, or custom days). Retired/archived assets are automatically excluded.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {["30", "60", "90"].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    disabled={!isAdmin}
                    onClick={() => setFormValues((prev) => ({ ...prev, warranty_alert_days: preset }))}
                    className={cn(
                      "rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors",
                      currentWarrantyDays === preset
                        ? "border-[#0066B3] bg-[#0066B3] text-white"
                        : "border-slate-300 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                    )}
                  >
                    {preset} Days
                  </button>
                ))}
                <Input
                  type="number"
                  min={1}
                  max={3650}
                  disabled={!isAdmin}
                  value={currentWarrantyDays}
                  onChange={(e) => setFormValues((prev) => ({ ...prev, warranty_alert_days: e.target.value }))}
                  className="h-7 w-20 text-xs"
                  aria-label="Custom warranty alert days"
                />
              </div>
            </div>
          </div>

          <h3 className="mb-4 text-sm font-bold text-slate-800 dark:text-slate-100">
            General Settings
          </h3>
          <form onSubmit={handleSave} className="space-y-4">
            {settings.map((s) => (
              <div key={s.key} className="grid grid-cols-1 gap-2 border-b border-slate-100 pb-3 dark:border-slate-800 sm:grid-cols-2">
                <div>
                  <p className="text-xs font-semibold text-slate-800 dark:text-slate-200">{formatSettingTitle(s.key)}</p>
                  <p className="text-[11px] text-slate-500">{s.description}</p>
                </div>
                <Input
                  disabled={!isAdmin}
                  value={formValues[s.key] ?? ""}
                  onChange={(e) => setFormValues((prev) => ({ ...prev, [s.key]: e.target.value }))}
                />
              </div>
            ))}
            {isAdmin && (
              <div className="flex justify-end">
                <Button type="submit">
                  <Save className="h-4 w-4" /> Save Settings
                </Button>
              </div>
            )}
          </form>
        </Card>

        <Card className="space-y-4 p-5">
          <h3 className="flex items-center gap-2 text-sm font-bold uppercase tracking-wider text-slate-500">
            <Database className="h-4 w-4 text-[#0066B3]" /> System Telemetry &amp; Environment
          </h3>
          <div className="rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-950">
            <p className="flex justify-between">
              <span className="text-slate-500">API Health:</span>
              <span className="font-bold text-emerald-600 uppercase">{dbHealth?.status || "checking"}</span>
            </p>
            <p className="mt-1.5 flex justify-between">
              <span className="text-slate-500">Database Engine:</span>
              <span className="font-mono font-bold uppercase text-[#0066B3]">{dbHealth?.database || "—"}</span>
            </p>
            <p className="mt-1.5 flex justify-between">
              <span className="text-slate-500">Environment:</span>
              <span className="font-semibold uppercase text-slate-700 dark:text-slate-200">{dbHealth?.environment || "development"}</span>
            </p>
            {telemetry && (
              <>
                <p className="mt-1.5 flex justify-between">
                  <span className="text-slate-500">Background Alert Scheduler:</span>
                  <span className="font-semibold text-[#0066B3]">{telemetry.scheduler_enabled ? "Enabled" : "Disabled"}</span>
                </p>
                <p className="mt-1.5 flex justify-between">
                  <span className="text-slate-500">Errors (5xx / DB / Notif / Job):</span>
                  <span className="font-mono font-semibold">
                    {telemetry.metrics.server_error_count} / {telemetry.metrics.db_error_count} /{" "}
                    {telemetry.metrics.notification_failure_count} / {telemetry.metrics.scheduler_failure_count}
                  </span>
                </p>
              </>
            )}
          </div>
          <div className="rounded-lg border border-sky-200 bg-sky-50/70 p-3 text-xs text-slate-800 dark:border-sky-900 dark:bg-sky-950/30 dark:text-slate-200">
            <p className="flex items-center gap-1.5 font-bold">
              <ShieldCheck className="h-4 w-4 text-[#0066B3]" /> CMRL Nandanam HQ Telemetry
            </p>
            <p className="mt-1 leading-relaxed">
              Structured logging, security headers, live WebSockets, QR generation, and scheduled alert checks are tracked here. See SETUP.md for production deployment requirements.
            </p>
          </div>

          {isAdmin && schedulerRuns.length > 0 && (
            <div className="border-t border-slate-200 pt-3 dark:border-slate-800">
              <h4 className="mb-2 text-xs font-bold text-slate-700 dark:text-slate-200">Recent Alert Scan Jobs</h4>
              <div className="max-h-40 space-y-1.5 overflow-y-auto text-[11px]">
                {schedulerRuns.slice(0, 6).map((run) => (
                  <div
                    key={run.id}
                    className="flex items-center justify-between rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-950"
                  >
                    <div>
                      <span className="font-mono font-semibold">{run.trigger_type}</span>{" "}
                      <span className={run.status === "SUCCESS" ? "text-emerald-600 font-bold" : "text-red-600 font-bold"}>
                        {run.status}
                      </span>
                      <span className="text-slate-400"> • {run.alerts_generated} alerts ({run.duration_ms}ms)</span>
                    </div>
                    <span className="text-slate-400">att {run.attempt_count}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {isAdmin && (
            <div className="border-t border-slate-200 pt-4 dark:border-slate-800">
              <h4 className="text-xs font-bold text-slate-700 dark:text-slate-200">Reset Official Data</h4>
              <p className="mt-1 text-xs text-slate-500">
                Clear temporary operational records and restore the 20 official CMRL laptop records.
              </p>
              {purgeSuccess && (
                <div className="mt-2 rounded bg-emerald-50 p-2 text-xs font-medium text-emerald-700">
                  {purgeSuccess}
                </div>
              )}
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="mt-3 border-red-200 text-red-600 hover:bg-red-50 hover:text-red-700 dark:border-red-900 dark:text-red-400 dark:hover:bg-red-950/40"
                onClick={() => {
                  setPurgeErr("");
                  setPurgeSuccess("");
                  setPurgeModalOpen(true);
                }}
              >
                <Trash2 className="h-3.5 w-3.5" /> Reset to Official CMRL Data
              </Button>
            </div>
          )}
        </Card>
      </div>

      {isAdmin && (
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-5 py-3 dark:border-slate-800 dark:bg-slate-950">
            <h3 className="text-sm font-bold">Permanent System Audit Trail</h3>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => api.get<AuditEntry[]>("/settings/audit-logs").then((r) => setAuditLogs(r.data))}
            >
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </Button>
          </div>
          <div className="max-h-80 overflow-y-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                <tr>
                  <th className="px-4 py-2.5">Timestamp</th>
                  <th className="px-4 py-2.5">Actor</th>
                  <th className="px-4 py-2.5">Action</th>
                  <th className="px-4 py-2.5">Entity</th>
                  <th className="px-4 py-2.5">Summary</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {auditLogs.map((l) => (
                  <tr key={l.id}>
                    <td className="px-4 py-2.5 font-mono text-slate-500">{formatDateTime(l.created_at)}</td>
                    <td className="px-4 py-2.5 font-semibold">{l.username}</td>
                    <td className="px-4 py-2.5 font-mono text-[#0066B3]">{l.action}</td>
                    <td className="px-4 py-2.5 font-mono">{l.entity_id}</td>
                    <td className="px-4 py-2.5">{l.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <Modal
        open={purgeModalOpen}
        onClose={() => !purging && setPurgeModalOpen(false)}
        title="Reset to Official CMRL Data"
      >
        <div className="space-y-4">
          {purgeErr && (
            <div className="rounded-lg bg-red-50 p-2.5 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">
              {purgeErr}
            </div>
          )}
          <p className="text-sm text-slate-700 dark:text-slate-300">
            This will remove all temporary test changes and restore the <strong>20 official CMRL laptop records</strong>{" "}
            (<span className="font-mono">CMRL-LAPTOP-001</span> to <span className="font-mono">020</span>).
          </p>
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
            <p className="font-bold">What stays intact:</p>
            <ul className="mt-1 list-disc pl-4 space-y-0.5 text-slate-600 dark:text-slate-300">
              <li>All CMRL locations, departments, and categories</li>
              <li>The 20 official CMRL laptop records</li>
              <li>User accounts and permissions</li>
            </ul>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" disabled={purging} onClick={() => setPurgeModalOpen(false)}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="danger"
              disabled={purging}
              onClick={async () => {
                setPurging(true);
                setPurgeErr("");
                try {
                  const res = await api.post<{ message: string }>("/settings/purge-demo-data");
                  setPurgeSuccess(res.data.message);
                  setPurgeModalOpen(false);
                  const logs = await api.get<AuditEntry[]>("/settings/audit-logs");
                  setAuditLogs(logs.data);
                } catch (err) {
                  setPurgeErr(getApiErrorMessage(err, "Failed to reset database"));
                } finally {
                  setPurging(false);
                }
              }}
            >
              {purging ? "Resetting..." : "Confirm Reset"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

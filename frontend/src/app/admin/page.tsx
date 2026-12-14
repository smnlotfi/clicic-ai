"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AdminConfigOut,
  AgentMetricsOut,
  ApiError,
  ChannelStatusOut,
  UserResponse,
  apiFetch,
} from "@/lib/api";
import { useLocale } from "@/components/LocaleProvider";
import { LanguageToggle } from "@/components/LanguageToggle";
import { toNumberLocale } from "@/lib/format";
import {
  BlockCircleIcon,
  ChatIcon,
  PlusBrandIcon,
  SparkleIcon,
} from "@/components/Icons";

type AdminTab = "overview" | "channels" | "config";

export default function AdminPage() {
  const router = useRouter();
  const { locale, t } = useLocale();

  const [user, setUser] = useState<UserResponse | null>(null);
  const [tab, setTab] = useState<AdminTab>("overview");
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  const [metrics, setMetrics] = useState<AgentMetricsOut | null>(null);
  const [channels, setChannels] = useState<ChannelStatusOut[]>([]);
  const [config, setConfig] = useState<AdminConfigOut | null>(null);

  // Editable clinic info fields
  const [infoHours, setInfoHours] = useState("");
  const [infoPhone, setInfoPhone] = useState("");
  const [infoLocation, setInfoLocation] = useState("");
  const [infoPolicy, setInfoPolicy] = useState("");
  const [savingInfo, setSavingInfo] = useState(false);

  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3500);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const me = await apiFetch<UserResponse>("/auth/me");
        if (me.role === "doctor") {
          router.replace("/doctor");
          return;
        }
        if (me.role !== "admin") {
          router.replace("/patient");
          return;
        }
        if (cancelled) return;
        setUser(me);

        const [m, ch, cfg] = await Promise.all([
          apiFetch<AgentMetricsOut>("/admin/metrics"),
          apiFetch<{ channels: ChannelStatusOut[] }>("/admin/channels"),
          apiFetch<AdminConfigOut>("/admin/config"),
        ]);
        if (cancelled) return;
        setMetrics(m);
        setChannels(ch.channels || []);
        setConfig(cfg);
        setInfoHours(cfg.clinic_info?.hours || "");
        setInfoPhone(cfg.clinic_info?.phone || "");
        setInfoLocation(cfg.clinic_info?.location || "");
        setInfoPolicy(cfg.clinic_info?.cancellation_policy || "");
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/login");
          return;
        }
        if (!cancelled) {
          setErrorBanner(err instanceof Error ? err.message : "Failed to load admin portal");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function handleLogout() {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    router.replace("/login");
  }

  async function handleSaveClinicInfo(e: React.FormEvent) {
    e.preventDefault();
    setSavingInfo(true);
    setErrorBanner(null);
    try {
      const res = await apiFetch<{ clinic_info: Record<string, string> }>("/admin/clinic-info", {
        method: "PUT",
        body: JSON.stringify({
          items: {
            hours: infoHours,
            phone: infoPhone,
            location: infoLocation,
            cancellation_policy: infoPolicy,
          },
        }),
      });
      setConfig((prev) => (prev ? { ...prev, clinic_info: res.clinic_info } : prev));
      showToast(t.clinicInfoSaved);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to update clinic info");
    } finally {
      setSavingInfo(false);
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#f3f8f7] text-[#4f625f]">
        {t.loading}
      </div>
    );
  }

  const errorPct = metrics ? `${(metrics.error_rate * 100).toFixed(1)}%` : "0%";
  const costUsd = metrics ? `$${metrics.total_cost_usd.toFixed(4)}` : "$0.0000";
  const todayUsd = metrics ? `$${metrics.today_cost_usd.toFixed(4)}` : "$0.0000";

  const navItems = (
    <nav className="flex flex-col gap-1.5" aria-label="Admin navigation">
      <button
        type="button"
        onClick={() => {
          setTab("overview");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          tab === "overview"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <SparkleIcon size={18} />
        <span>{t.navAdminOverview}</span>
      </button>
      <button
        type="button"
        onClick={() => {
          setTab("channels");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          tab === "channels"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <ChatIcon size={18} />
        <span>{t.navAdminChannels}</span>
      </button>
      <button
        type="button"
        onClick={() => {
          setTab("config");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          tab === "config"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <BlockCircleIcon size={18} />
        <span>{t.navAdminConfig}</span>
      </button>
    </nav>
  );

  return (
    <div className="min-h-screen bg-[#f3f8f7] text-[#10211f] flex flex-col md:flex-row pb-20 md:pb-8">
      {/* Desktop Sidebar */}
      <aside className="hidden md:flex w-64 shrink-0 bg-white border-e border-[#dbe8e5] flex-col justify-between p-4 sticky top-0 h-screen z-20">
        <div className="space-y-6">
          <div className="flex items-center gap-2.5 px-1">
            <div className="w-9 h-9 rounded-[10px] bg-[#0f766e] text-white flex items-center justify-center shrink-0">
              <PlusBrandIcon size={18} />
            </div>
            <div className="min-w-0">
              <span className="font-bold text-[16px] text-[#10211f] block truncate">{t.brand}</span>
              <span className="text-[11px] text-[#4f625f] block">{t.adminPortal}</span>
            </div>
          </div>
          {navItems}
        </div>

        <div className="pt-4 border-t border-[#dbe8e5] space-y-3">
          <LanguageToggle />
          <div className="text-xs font-semibold text-[#10211f] truncate px-1">
            {user?.full_name}
          </div>
          <button
            type="button"
            onClick={handleLogout}
            className="sc-btn-ghost w-full min-h-[38px] text-xs"
          >
            {t.logout}
          </button>
        </div>
      </aside>

      {/* Mobile Drawer Sidebar */}
      {mobileSidebarOpen && (
        <div className="md:hidden fixed inset-0 z-50 flex">
          <div
            className="fixed inset-0 bg-black/40"
            onClick={() => setMobileSidebarOpen(false)}
          />
          <aside className="relative w-72 max-w-[82vw] bg-white h-full flex flex-col justify-between p-4 shadow-xl z-10">
            <div className="space-y-6">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <div className="w-8 h-8 rounded-lg bg-[#0f766e] text-white flex items-center justify-center">
                    <PlusBrandIcon size={16} />
                  </div>
                  <span className="font-bold text-sm">{t.adminPortal}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setMobileSidebarOpen(false)}
                  className="text-xs font-semibold text-[#4f625f] px-2 py-1"
                >
                  {t.close}
                </button>
              </div>
              {navItems}
            </div>
            <div className="pt-4 border-t border-[#dbe8e5] space-y-3">
              <LanguageToggle />
              <div className="text-xs font-semibold text-[#10211f] truncate">
                {user?.full_name}
              </div>
              <button
                type="button"
                onClick={handleLogout}
                className="sc-btn-ghost w-full min-h-[38px] text-xs"
              >
                {t.logout}
              </button>
            </div>
          </aside>
        </div>
      )}

      <div className="flex-1 min-w-0 flex flex-col">
        {/* Mobile Header */}
        <header className="flex md:hidden h-14 px-4 bg-white border-b border-[#dbe8e5] items-center justify-between sticky top-0 z-20">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              aria-label={t.menuLabel}
              className="w-8 h-8 rounded-lg border border-[#dbe8e5] grid place-items-center text-[#10211f]"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                <path d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>
            <span className="font-bold text-sm">{t.adminPortal}</span>
          </div>
          <LanguageToggle compact />
        </header>

        <main className="w-full max-w-[1200px] mx-auto px-4 md:px-6 pt-5 flex-1">
          {toast && (
            <div className="mb-4 rounded-xl border border-[#b6d9d4] bg-[#e9f6f4] px-4 py-2.5 text-sm font-semibold text-[#0b5c55]">
              {toast}
            </div>
          )}
          {errorBanner && (
            <div className="mb-4 rounded-xl border border-[#e9a79f] bg-[#fde9e6] px-4 py-2.5 text-sm font-semibold text-[#7a1d14]">
              {errorBanner}
            </div>
          )}

          {tab === "overview" && (
            <section className="space-y-5">
              <div>
                <h1 className="text-lg md:text-xl font-bold text-[#10211f]">{t.metricsTitle}</h1>
                <p className="text-xs md:text-sm text-[#4f625f] mt-1">{t.metricsSubtitle}</p>
              </div>

              {metrics && (
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5 md:gap-4">
                  <div className="sc-card p-4">
                    <div className="text-xs text-[#4f625f] mb-1">{t.metricTotalRuns}</div>
                    <div className="text-2xl font-bold text-[#10211f]">
                      {toNumberLocale(metrics.total_runs, locale)}
                    </div>
                  </div>
                  <div className="sc-card p-4">
                    <div className="text-xs text-[#4f625f] mb-1">{t.metricAvgLatency}</div>
                    <div className="text-2xl font-bold text-[#0f766e]">
                      {toNumberLocale(Math.round(metrics.avg_latency_ms), locale)}
                    </div>
                  </div>
                  <div className="sc-card p-4">
                    <div className="text-xs text-[#4f625f] mb-1">{t.metricErrorRate}</div>
                    <div className="text-2xl font-bold text-[#10211f]" dir="ltr">
                      {errorPct}
                    </div>
                  </div>
                  <div className="sc-card p-4">
                    <div className="text-xs text-[#4f625f] mb-1">{t.metricTotalCost}</div>
                    <div className="text-2xl font-bold text-[#0f766e]" dir="ltr">
                      {costUsd}
                    </div>
                  </div>

                  <div className="sc-card p-4">
                    <div className="text-xs text-[#4f625f] mb-1">{t.metricPromptTokens}</div>
                    <div className="text-xl font-bold text-[#10211f]">
                      {toNumberLocale(metrics.total_prompt_tokens, locale)}
                    </div>
                  </div>
                  <div className="sc-card p-4">
                    <div className="text-xs text-[#4f625f] mb-1">{t.metricCompletionTokens}</div>
                    <div className="text-xl font-bold text-[#10211f]">
                      {toNumberLocale(metrics.total_completion_tokens, locale)}
                    </div>
                  </div>
                  <div className="sc-card p-4">
                    <div className="text-xs text-[#4f625f] mb-1">{t.todayCostUsd}</div>
                    <div className="text-xl font-bold text-[#0f766e]" dir="ltr">
                      {todayUsd}
                    </div>
                  </div>
                  <div className="sc-card p-4">
                    <div className="text-xs text-[#4f625f] mb-1">{t.metricFallbackCalls}</div>
                    <div className="text-xl font-bold text-[#8a5200]">
                      {toNumberLocale(metrics.fallback_calls, locale)}
                    </div>
                  </div>

                  <div className="sc-card p-4 col-span-2">
                    <div className="text-xs text-[#4f625f] mb-1">{t.dailyGlobalCap}</div>
                    <div className="text-lg font-bold text-[#10211f]" dir="ltr">
                      ${metrics.daily_cost_cap_usd_global.toFixed(2)} / day
                    </div>
                  </div>
                  <div className="sc-card p-4 col-span-2">
                    <div className="text-xs text-[#4f625f] mb-1">{t.dailyPerUserCap}</div>
                    <div className="text-lg font-bold text-[#10211f]" dir="ltr">
                      ${metrics.daily_cost_cap_usd_per_user.toFixed(2)} / user / day
                    </div>
                  </div>
                </div>
              )}
            </section>
          )}

          {tab === "channels" && (
            <section className="space-y-5">
              <div>
                <h1 className="text-lg md:text-xl font-bold text-[#10211f]">
                  {t.activeChannelsTitle}
                </h1>
                <p className="text-xs md:text-sm text-[#4f625f] mt-1">
                  {t.activeChannelsSubtitle}
                </p>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {channels.map((ch) => (
                  <div key={ch.channel} className="sc-card p-5 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <div className="font-bold text-base text-[#10211f]">{ch.label}</div>
                      <span className={ch.active ? "sc-chip" : "sc-chip-warn"}>
                        {ch.active ? t.channelActive : t.channelPending}
                      </span>
                    </div>
                    <div className="text-xs text-[#4f625f] space-y-1">
                      <div className="flex items-center justify-between">
                        <span>{t.linkedIdentities}:</span>
                        <b className="text-[#10211f]">
                          {toNumberLocale(ch.linked_identities, locale)}
                        </b>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <span>{t.webhookPath}:</span>
                        <code className="text-[11px] bg-[#f3f8f7] px-2 py-0.5 rounded" dir="ltr">
                          {ch.webhook_path}
                        </code>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {tab === "config" && config && (
            <section className="space-y-6">
              <div>
                <h1 className="text-lg md:text-xl font-bold text-[#10211f]">
                  {t.runtimeConfigTitle}
                </h1>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] mb-1">{t.cfgTimezone}</div>
                  <div className="text-sm font-bold text-[#10211f]" dir="ltr">
                    {config.runtime.clinic_timezone}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] mb-1">{t.cfgEmergency}</div>
                  <div className="text-sm font-bold text-[#b42318]" dir="ltr">
                    {config.runtime.emergency_number}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] mb-1">{t.cfgCancelHours}</div>
                  <div className="text-sm font-bold text-[#10211f]">
                    {toNumberLocale(config.runtime.cancellation_min_hours, locale)}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] mb-1">{t.cfgMaxDays}</div>
                  <div className="text-sm font-bold text-[#10211f]">
                    {toNumberLocale(config.runtime.max_booking_days_ahead, locale)}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] mb-1">{t.cfgRetentionDays}</div>
                  <div className="text-sm font-bold text-[#10211f]">
                    {toNumberLocale(config.runtime.message_retention_days, locale)}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] mb-1">{t.cfgAgentModel}</div>
                  <div className="text-xs font-bold text-[#0f766e] truncate" dir="ltr">
                    {config.runtime.llm_model_agent}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] mb-1">{t.cfgFallbackModel}</div>
                  <div className="text-xs font-bold text-[#10211f] truncate" dir="ltr">
                    {config.runtime.llm_model_agent_fallback}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] mb-1">{t.cfgBaseUrl}</div>
                  <span className={config.runtime.llm_base_url_configured ? "sc-chip" : "sc-chip-warn"}>
                    {config.runtime.llm_base_url_configured ? t.cfgConfigured : t.cfgDefaultOpenAI}
                  </span>
                </div>
              </div>

              <div className="sc-card p-5 max-w-2xl">
                <h2 className="text-base font-bold text-[#10211f] mb-4">
                  {t.clinicInfoEditTitle}
                </h2>
                <form onSubmit={handleSaveClinicInfo} className="space-y-3.5">
                  <div>
                    <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                      {t.clinicHoursLabel}
                    </label>
                    <input
                      type="text"
                      value={infoHours}
                      onChange={(e) => setInfoHours(e.target.value)}
                      className="sc-input w-full"
                      dir="auto"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                      {t.clinicPhoneLabel}
                    </label>
                    <input
                      type="text"
                      value={infoPhone}
                      onChange={(e) => setInfoPhone(e.target.value)}
                      className="sc-input w-full"
                      dir="ltr"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                      {t.clinicAddressLabel}
                    </label>
                    <input
                      type="text"
                      value={infoLocation}
                      onChange={(e) => setInfoLocation(e.target.value)}
                      className="sc-input w-full"
                      dir="auto"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                      {t.clinicPolicyLabel}
                    </label>
                    <textarea
                      rows={2}
                      value={infoPolicy}
                      onChange={(e) => setInfoPolicy(e.target.value)}
                      className="sc-input w-full"
                      dir="auto"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={savingInfo}
                    className="sc-btn px-5 py-2.5 text-sm disabled:opacity-60"
                  >
                    {savingInfo ? t.loading : t.save}
                  </button>
                </form>
              </div>
            </section>
          )}
        </main>
      </div>

      {/* Mobile Bottom Nav */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 h-14 bg-white border-t border-[#dbe8e5] grid grid-cols-3 z-20">
        <button
          type="button"
          onClick={() => setTab("overview")}
          className={`flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${
            tab === "overview" ? "text-[#0f766e]" : "text-[#4f625f]"
          }`}
        >
          <SparkleIcon size={18} />
          <span>{t.navAdminOverviewShort}</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("channels")}
          className={`flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${
            tab === "channels" ? "text-[#0f766e]" : "text-[#4f625f]"
          }`}
        >
          <ChatIcon size={18} />
          <span>{t.navAdminChannelsShort}</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("config")}
          className={`flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${
            tab === "config" ? "text-[#0f766e]" : "text-[#4f625f]"
          }`}
        >
          <BlockCircleIcon size={18} />
          <span>{t.navAdminConfigShort}</span>
        </button>
      </nav>
    </div>
  );
}

"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AgentMetricsOut, ApiError, UserResponse, apiFetch } from "@/lib/api";
import { useLocale } from "@/components/LocaleProvider";
import { LanguageToggle } from "@/components/LanguageToggle";
import { toNumberLocale } from "@/lib/format";
import {
  BlockCircleIcon,
  CalendarIcon,
  ClockIcon,
  PlusBrandIcon,
  SparkleIcon,
} from "@/components/Icons";

export default function DoctorMetricsPage() {
  const router = useRouter();
  const { locale, t } = useLocale();

  const [user, setUser] = useState<UserResponse | null>(null);
  const [metrics, setMetrics] = useState<AgentMetricsOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const me = await apiFetch<UserResponse>("/auth/me");
        if (me.role !== "doctor") {
          router.replace("/patient");
          return;
        }
        if (cancelled) return;
        setUser(me);

        const data = await apiFetch<AgentMetricsOut>("/doctor/metrics");
        if (!cancelled) setMetrics(data);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/login");
          return;
        }
        if (!cancelled) {
          setErrorBanner(err instanceof Error ? err.message : "Failed to load metrics");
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

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#f3f8f7] text-[#4f625f]">
        {t.loading}
      </div>
    );
  }

  const errorPct = metrics ? `${(metrics.error_rate * 100).toFixed(1)}%` : "0%";
  const costUsd = metrics ? `$${metrics.total_cost_usd.toFixed(4)}` : "$0.0000";

  const navItems = (
    <nav className="flex flex-col gap-1.5" aria-label="Doctor navigation">
      <Link
        href="/doctor?tab=today"
        onClick={() => setMobileSidebarOpen(false)}
        className="w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm text-[#4f625f] hover:bg-[#f3f8f7] transition text-start"
      >
        <CalendarIcon size={18} />
        <span>{t.navDoctorToday}</span>
      </Link>
      <Link
        href="/doctor?tab=all"
        onClick={() => setMobileSidebarOpen(false)}
        className="w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm text-[#4f625f] hover:bg-[#f3f8f7] transition text-start"
      >
        <ClockIcon size={18} />
        <span>{t.navDoctorAll}</span>
      </Link>
      <Link
        href="/doctor?tab=schedule"
        onClick={() => setMobileSidebarOpen(false)}
        className="w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm text-[#4f625f] hover:bg-[#f3f8f7] transition text-start"
      >
        <BlockCircleIcon size={18} />
        <span>{t.navDoctorSchedule}</span>
      </Link>
      <span className="w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm bg-[#d8f1ed] text-[#0b5c55] font-bold">
        <SparkleIcon size={18} />
        <span>{t.navDoctorMetrics}</span>
      </span>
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
              <span className="text-[11px] text-[#4f625f] block">{t.doctorPortal}</span>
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
                  <span className="font-bold text-sm">{t.doctorPortal}</span>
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
            <span className="font-bold text-sm">{t.navDoctorMetrics}</span>
          </div>
          <LanguageToggle compact />
        </header>

        <main className="w-full max-w-[1200px] mx-auto px-4 md:px-6 pt-5 flex-1">
          <div className="mb-5">
            <h1 className="text-lg md:text-xl font-bold text-[#10211f]">{t.metricsTitle}</h1>
            <p className="text-xs md:text-sm text-[#4f625f] mt-1">{t.metricsSubtitle}</p>
          </div>

          {errorBanner && (
            <div className="mb-4 rounded-xl border border-[#e9a79f] bg-[#fde9e6] px-4 py-2.5 text-sm font-semibold text-[#7a1d14]">
              {errorBanner}
            </div>
          )}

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
              <div className="sc-card p-4 col-span-2 lg:col-span-2">
                <div className="text-xs text-[#4f625f] mb-1">{t.metricFallbackCalls}</div>
                <div className="text-xl font-bold text-[#8a5200]">
                  {toNumberLocale(metrics.fallback_calls, locale)}
                </div>
              </div>
            </div>
          )}
        </main>
      </div>

      {/* Mobile Bottom Nav */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 h-14 bg-white border-t border-[#dbe8e5] grid grid-cols-4 z-20">
        <Link
          href="/doctor?tab=today"
          className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold text-[#4f625f]"
        >
          <CalendarIcon size={18} />
          <span>{t.navDoctorTodayShort}</span>
        </Link>
        <Link
          href="/doctor?tab=all"
          className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold text-[#4f625f]"
        >
          <ClockIcon size={18} />
          <span>{t.navDoctorAllShort}</span>
        </Link>
        <Link
          href="/doctor?tab=schedule"
          className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold text-[#4f625f]"
        >
          <BlockCircleIcon size={18} />
          <span>{t.navDoctorScheduleShort}</span>
        </Link>
        <span className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold text-[#0f766e]">
          <SparkleIcon size={18} />
          <span>{t.navDoctorMetricsShort}</span>
        </span>
      </nav>
    </div>
  );
}

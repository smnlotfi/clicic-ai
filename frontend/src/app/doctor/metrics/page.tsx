"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AgentMetricsOut, ApiError, UserResponse, apiFetch } from "@/lib/api";
import { useLocale } from "@/components/LocaleProvider";
import { LanguageToggle } from "@/components/LanguageToggle";
import { toNumberLocale } from "@/lib/format";
import { CalendarIcon, ClockIcon, PlusBrandIcon, SparkleIcon } from "@/components/Icons";

export default function DoctorMetricsPage() {
  const router = useRouter();
  const { locale, t } = useLocale();

  const [user, setUser] = useState<UserResponse | null>(null);
  const [metrics, setMetrics] = useState<AgentMetricsOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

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

  return (
    <div className="min-h-screen bg-[#f3f8f7] text-[#10211f] flex flex-col pb-20 md:pb-8">
      {/* Desktop Header */}
      <header className="hidden md:flex h-16 px-6 bg-white border-b border-[#dbe8e5] items-center justify-between sticky top-0 z-20">
        <div className="flex items-center gap-6">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-[#0f766e] text-white flex items-center justify-center">
              <PlusBrandIcon size={18} />
            </div>
            <span className="font-bold text-base text-[#10211f]">{t.brand}</span>
          </div>

          <nav className="flex items-center gap-1.5">
            <Link
              href="/doctor"
              className="px-3.5 py-2 rounded-lg text-sm font-semibold text-[#4f625f] hover:bg-[#f3f8f7] transition-colors"
            >
              {t.navDoctorToday}
            </Link>
            <Link
              href="/doctor"
              className="px-3.5 py-2 rounded-lg text-sm font-semibold text-[#4f625f] hover:bg-[#f3f8f7] transition-colors"
            >
              {t.navDoctorAll}
            </Link>
            <span className="px-3.5 py-2 rounded-lg text-sm font-semibold bg-[#e9f6f4] text-[#0f766e]">
              {t.navDoctorMetrics}
            </span>
          </nav>
        </div>

        <div className="flex items-center gap-3">
          <LanguageToggle />
          <span className="text-sm text-[#4f625f] font-medium">{user?.full_name}</span>
          <button
            type="button"
            onClick={handleLogout}
            className="sc-btn-ghost px-3 py-1.5 text-xs"
          >
            {t.logout}
          </button>
        </div>
      </header>

      {/* Mobile Header */}
      <header className="flex md:hidden h-14 px-4 bg-white border-b border-[#dbe8e5] items-center justify-between sticky top-0 z-20">
        <div className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-lg bg-[#0f766e] text-white flex items-center justify-center">
            <PlusBrandIcon size={16} />
          </div>
          <span className="font-bold text-sm">{t.navDoctorMetrics}</span>
        </div>
        <div className="flex items-center gap-2">
          <LanguageToggle compact />
          <button
            type="button"
            onClick={handleLogout}
            className="text-xs font-semibold text-[#4f625f] px-2 py-1"
          >
            {t.logout}
          </button>
        </div>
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

      {/* Mobile Bottom Nav */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 h-14 bg-white border-t border-[#dbe8e5] grid grid-cols-3 z-20">
        <Link
          href="/doctor"
          className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold text-[#4f625f]"
        >
          <CalendarIcon size={18} />
          <span>{t.navDoctorTodayShort}</span>
        </Link>
        <Link
          href="/doctor"
          className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold text-[#4f625f]"
        >
          <ClockIcon size={18} />
          <span>{t.navDoctorAllShort}</span>
        </Link>
        <span className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold text-[#0f766e]">
          <SparkleIcon size={18} />
          <span>{t.navDoctorMetricsShort}</span>
        </span>
      </nav>
    </div>
  );
}

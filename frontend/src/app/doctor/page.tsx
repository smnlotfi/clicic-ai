"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ApiError,
  AppointmentOut,
  SummaryOut,
  TimeBlockOut,
  UserResponse,
  WorkingHourItem,
  WorkingHourOut,
  apiFetch,
} from "@/lib/api";
import { useLocale } from "@/components/LocaleProvider";
import { LanguageToggle } from "@/components/LanguageToggle";
import {
  formatDateHeading,
  formatDateShort,
  formatTime,
  isTodayLocal,
  toNumberLocale,
} from "@/lib/format";
import {
  BlockCircleIcon,
  CalendarIcon,
  ClockIcon,
  PlusBrandIcon,
  SparkleIcon,
} from "@/components/Icons";

type DoctorTab = "today" | "all" | "schedule";

interface ShiftInput {
  start_time: string;
  end_time: string;
}

type WeeklyScheduleMap = Record<number, ShiftInput[]>;

const EMPTY_SCHEDULE: WeeklyScheduleMap = {
  0: [],
  1: [],
  2: [],
  3: [],
  4: [],
  5: [],
  6: [],
};

export default function DoctorPage() {
  const router = useRouter();
  const { locale, t } = useLocale();

  const [user, setUser] = useState<UserResponse | null>(null);
  const [appointments, setAppointments] = useState<AppointmentOut[]>([]);
  const [timeBlocks, setTimeBlocks] = useState<TimeBlockOut[]>([]);
  const [summaryMap, setSummaryMap] = useState<Record<string, SummaryOut | null>>({});
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState<DoctorTab>("today");
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  // Working hours state
  const [schedule, setSchedule] = useState<WeeklyScheduleMap>(EMPTY_SCHEDULE);
  const [scheduleBusy, setScheduleBusy] = useState(false);

  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  // Time-block form state
  const [blockStart, setBlockStart] = useState("");
  const [blockEnd, setBlockEnd] = useState("");
  const [blockReason, setBlockReason] = useState("");
  const [blockBusy, setBlockBusy] = useState(false);
  const [mobileBlockOpen, setMobileBlockOpen] = useState(false);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const q = new URLSearchParams(window.location.search).get("tab");
      if (q === "all" || q === "schedule" || q === "today") {
        setTab(q);
      }
    }
  }, []);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3500);
  }, []);

  const fetchSummaryFor = useCallback(async (apptId: string) => {
    try {
      const s = await apiFetch<SummaryOut>(`/doctor/appointments/${apptId}/summary`);
      setSummaryMap((prev) => ({ ...prev, [apptId]: s }));
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setSummaryMap((prev) => ({ ...prev, [apptId]: null }));
      }
    }
  }, []);

  const hydrateSchedule = useCallback((rows: WorkingHourOut[]) => {
    const next: WeeklyScheduleMap = { 0: [], 1: [], 2: [], 3: [], 4: [], 5: [], 6: [] };
    for (const r of rows) {
      if (next[r.weekday]) {
        next[r.weekday].push({
          start_time: r.start_time.slice(0, 5),
          end_time: r.end_time.slice(0, 5),
        });
      }
    }
    setSchedule(next);
  }, []);

  const loadData = useCallback(async () => {
    try {
      const me = await apiFetch<UserResponse>("/auth/me");
      if (me.role !== "doctor") {
        router.replace("/patient");
        return;
      }
      setUser(me);

      const [appts, blocks, whRows] = await Promise.all([
        apiFetch<AppointmentOut[]>("/doctor/appointments"),
        apiFetch<TimeBlockOut[]>("/doctor/time-blocks"),
        apiFetch<WorkingHourOut[]>("/doctor/working-hours"),
      ]);
      const sortedAppts = [...appts].sort(
        (a, b) => new Date(a.start_time).getTime() - new Date(b.start_time).getTime(),
      );
      setAppointments(sortedAppts);
      setTimeBlocks(
        [...blocks].sort(
          (a, b) => new Date(a.start_time).getTime() - new Date(b.start_time).getTime(),
        ),
      );
      hydrateSchedule(whRows);

      const booked = sortedAppts.filter((a) => a.status === "booked");
      if (booked.length > 0) {
        setSelectedId((prev) => prev || booked[0].id);
      } else if (sortedAppts.length > 0) {
        setSelectedId((prev) => prev || sortedAppts[0].id);
      }

      await Promise.allSettled(booked.slice(0, 20).map((a) => fetchSummaryFor(a.id)));
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setErrorBanner(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [fetchSummaryFor, hydrateSchedule, router]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    if (selectedId && summaryMap[selectedId] === undefined) {
      fetchSummaryFor(selectedId);
    }
  }, [selectedId, summaryMap, fetchSummaryFor]);

  async function handleLogout() {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    router.replace("/login");
  }

  async function handleCreateBlock(e: React.FormEvent) {
    e.preventDefault();
    if (!blockStart || !blockEnd) return;
    setBlockBusy(true);
    setErrorBanner(null);
    try {
      const startIso = new Date(blockStart).toISOString();
      const endIso = new Date(blockEnd).toISOString();
      const created = await apiFetch<TimeBlockOut>("/doctor/time-blocks", {
        method: "POST",
        body: JSON.stringify({
          start_time: startIso,
          end_time: endIso,
          reason: blockReason.trim() || null,
        }),
      });
      setTimeBlocks((prev) =>
        [...prev, created].sort(
          (a, b) => new Date(a.start_time).getTime() - new Date(b.start_time).getTime(),
        ),
      );
      setBlockStart("");
      setBlockEnd("");
      setBlockReason("");
      setMobileBlockOpen(false);
      showToast(t.blockSuccess);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to create block");
    } finally {
      setBlockBusy(false);
    }
  }

  async function handleDeleteBlock(id: string) {
    setErrorBanner(null);
    try {
      await apiFetch(`/doctor/time-blocks/${id}`, { method: "DELETE" });
      setTimeBlocks((prev) => prev.filter((b) => b.id !== id));
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to delete block");
    }
  }

  function toggleDayWorking(day: number) {
    setSchedule((prev) => {
      const current = prev[day] || [];
      if (current.length > 0) {
        return { ...prev, [day]: [] };
      }
      return { ...prev, [day]: [{ start_time: "09:00", end_time: "17:00" }] };
    });
  }

  function addShift(day: number) {
    setSchedule((prev) => ({
      ...prev,
      [day]: [...(prev[day] || []), { start_time: "14:00", end_time: "18:00" }],
    }));
  }

  function removeShift(day: number, idx: number) {
    setSchedule((prev) => ({
      ...prev,
      [day]: (prev[day] || []).filter((_, i) => i !== idx),
    }));
  }

  function updateShift(day: number, idx: number, field: "start_time" | "end_time", val: string) {
    setSchedule((prev) => ({
      ...prev,
      [day]: (prev[day] || []).map((s, i) => (i === idx ? { ...s, [field]: val } : s)),
    }));
  }

  async function handleSaveWorkingHours() {
    setScheduleBusy(true);
    setErrorBanner(null);
    try {
      const items: WorkingHourItem[] = [];
      for (let d = 0; d <= 6; d += 1) {
        for (const s of schedule[d] || []) {
          if (s.start_time && s.end_time) {
            items.push({ weekday: d, start_time: s.start_time, end_time: s.end_time });
          }
        }
      }
      const saved = await apiFetch<WorkingHourOut[]>("/doctor/working-hours", {
        method: "PUT",
        body: JSON.stringify({ items }),
      });
      hydrateSchedule(saved);
      showToast(t.workingHoursSaved);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to save working hours");
    } finally {
      setScheduleBusy(false);
    }
  }

  const weekdayLabels: Record<number, string> = useMemo(
    () => ({
      0: t.weekdayMon,
      1: t.weekdayTue,
      2: t.weekdayWed,
      3: t.weekdayThu,
      4: t.weekdayFri,
      5: t.weekdaySat,
      6: t.weekdaySun,
    }),
    [t],
  );

  const orderedWeekdays = useMemo(
    () => (locale === "fa" ? [5, 6, 0, 1, 2, 3, 4] : [0, 1, 2, 3, 4, 5, 6]),
    [locale],
  );

  const todayBookedCount = useMemo(
    () => appointments.filter((a) => a.status === "booked" && isTodayLocal(a.start_time)).length,
    [appointments],
  );

  const summaryReadyCount = useMemo(
    () =>
      appointments.filter((a) => a.status === "booked" && Boolean(summaryMap[a.id])).length,
    [appointments, summaryMap],
  );

  const activeBlocksCount = useMemo(() => {
    const now = Date.now();
    return timeBlocks.filter((b) => new Date(b.end_time).getTime() >= now).length;
  }, [timeBlocks]);

  const visibleAppointments = useMemo(() => {
    if (tab === "all") return appointments;
    const now = Date.now() - 2 * 60 * 60 * 1000;
    return appointments.filter(
      (a) =>
        a.status === "booked" &&
        (isTodayLocal(a.start_time) || new Date(a.start_time).getTime() >= now),
    );
  }, [appointments, tab]);

  const visibleBlocks = useMemo(() => {
    if (tab === "all") return timeBlocks;
    const now = Date.now() - 2 * 60 * 60 * 1000;
    return timeBlocks.filter((b) => new Date(b.end_time).getTime() >= now);
  }, [timeBlocks, tab]);

  const selectedAppt = useMemo(
    () => appointments.find((a) => a.id === selectedId) || null,
    [appointments, selectedId],
  );

  const selectedSummary = selectedAppt ? summaryMap[selectedAppt.id] : undefined;
  const todayHeading = formatDateHeading(new Date().toISOString(), locale);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#f3f8f7] text-[#4f625f]">
        {t.loading}
      </div>
    );
  }

  const navItems = (
    <nav className="flex flex-col gap-1.5" aria-label="Doctor navigation">
      <button
        type="button"
        onClick={() => {
          setTab("today");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          tab === "today"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <CalendarIcon size={18} />
        <span>{t.navDoctorToday}</span>
      </button>
      <button
        type="button"
        onClick={() => {
          setTab("all");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          tab === "all"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <ClockIcon size={18} />
        <span>{t.navDoctorAll}</span>
      </button>
      <button
        type="button"
        onClick={() => {
          setTab("schedule");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          tab === "schedule"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <BlockCircleIcon size={18} />
        <span>{t.navDoctorSchedule}</span>
      </button>
      <Link
        href="/doctor/metrics"
        onClick={() => setMobileSidebarOpen(false)}
        className="w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm text-[#4f625f] hover:bg-[#f3f8f7] transition text-start"
      >
        <SparkleIcon size={18} />
        <span>{t.navDoctorMetrics}</span>
      </Link>
    </nav>
  );

  return (
    <div className="min-h-screen bg-[#f3f8f7] text-[#10211f] flex flex-col md:flex-row pb-24 md:pb-8">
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

      {/* Main Content Area */}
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
            <span className="font-bold text-sm">{t.doctorPortal}</span>
          </div>
          <div className="flex items-center gap-2">
            <LanguageToggle compact />
          </div>
        </header>

        <main className="w-full max-w-[1200px] mx-auto px-4 md:px-6 pt-4 md:pt-6 flex-1">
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

          {tab === "schedule" ? (
            /* WORKING HOURS SCHEDULE EDITOR */
            <section className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div>
                  <h1 className="text-lg md:text-xl font-bold text-[#10211f]">
                    {t.workingHoursTitle}
                  </h1>
                  <p className="text-xs md:text-sm text-[#4f625f] mt-1">
                    {t.workingHoursSubtitle}
                  </p>
                </div>
                <button
                  type="button"
                  disabled={scheduleBusy}
                  onClick={handleSaveWorkingHours}
                  className="sc-btn px-5 py-2.5 text-sm shrink-0 disabled:opacity-60"
                >
                  {scheduleBusy ? t.loading : t.saveWorkingHours}
                </button>
              </div>

              <div className="space-y-3">
                {orderedWeekdays.map((day) => {
                  const shifts = schedule[day] || [];
                  const isActive = shifts.length > 0;
                  return (
                    <div key={day} className="sc-card p-4 flex flex-col gap-3">
                      <div className="flex items-center justify-between gap-3 flex-wrap">
                        <div className="flex items-center gap-3">
                          <input
                            id={`day-${day}`}
                            type="checkbox"
                            checked={isActive}
                            onChange={() => toggleDayWorking(day)}
                            className="w-4 h-4 accent-[#0f766e] cursor-pointer"
                          />
                          <label
                            htmlFor={`day-${day}`}
                            className="font-bold text-sm text-[#10211f] cursor-pointer"
                          >
                            {weekdayLabels[day]}
                          </label>
                          <span className={isActive ? "sc-chip" : "sc-chip-warn"}>
                            {isActive ? t.dayWorking : t.dayOff}
                          </span>
                        </div>

                        {isActive && (
                          <button
                            type="button"
                            onClick={() => addShift(day)}
                            className="sc-btn-ghost px-3 py-1 text-xs min-h-[32px]"
                          >
                            {t.addShift}
                          </button>
                        )}
                      </div>

                      {isActive && (
                        <div className="space-y-2 ps-7">
                          {shifts.map((shift, idx) => (
                            <div key={idx} className="flex items-center gap-2.5 flex-wrap">
                              <label className="text-xs text-[#4f625f]">{t.shiftFrom}</label>
                              <input
                                type="time"
                                value={shift.start_time}
                                onChange={(e) =>
                                  updateShift(day, idx, "start_time", e.target.value)
                                }
                                className="sc-input py-1.5 text-sm"
                                dir="ltr"
                              />
                              <label className="text-xs text-[#4f625f]">{t.shiftTo}</label>
                              <input
                                type="time"
                                value={shift.end_time}
                                onChange={(e) =>
                                  updateShift(day, idx, "end_time", e.target.value)
                                }
                                className="sc-input py-1.5 text-sm"
                                dir="ltr"
                              />
                              <button
                                type="button"
                                onClick={() => removeShift(day, idx)}
                                className="text-xs font-semibold text-[#b42318] hover:underline px-2"
                              >
                                {t.removeShift}
                              </button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          ) : (
            <>
              {/* Desktop KPI Row (3 cards) */}
              <section className="hidden md:grid grid-cols-3 gap-4 mb-5">
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] font-medium mb-1">{t.doctorKpiToday}</div>
                  <div className="text-2xl font-bold text-[#10211f]">
                    {toNumberLocale(todayBookedCount, locale)}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] font-medium mb-1">
                    {t.doctorKpiSummary}
                  </div>
                  <div className="text-2xl font-bold text-[#0f766e]">
                    {toNumberLocale(summaryReadyCount, locale)}
                  </div>
                </div>
                <div className="sc-card p-4">
                  <div className="text-xs text-[#4f625f] font-medium mb-1">
                    {t.doctorKpiBlocks}
                  </div>
                  <div className="text-2xl font-bold text-[#10211f]">
                    {toNumberLocale(activeBlocksCount, locale)}
                  </div>
                </div>
              </section>

              {/* Mobile KPI Row (2 cards) */}
              <section className="grid md:hidden grid-cols-2 gap-2.5 mb-3.5">
                <div className="sc-card p-3">
                  <div className="text-[11px] text-[#4f625f] mb-0.5">{t.doctorKpiTodayShort}</div>
                  <div className="text-xl font-bold text-[#10211f]">
                    {toNumberLocale(todayBookedCount, locale)}
                  </div>
                </div>
                <div className="sc-card p-3">
                  <div className="text-[11px] text-[#4f625f] mb-0.5">
                    {t.doctorKpiSummaryShort}
                  </div>
                  <div className="text-xl font-bold text-[#0f766e]">
                    {toNumberLocale(summaryReadyCount, locale)}
                  </div>
                </div>
              </section>

              {/* Split Layout */}
              <div className="flex flex-col lg:flex-row gap-5 items-start">
                {/* Left Column: Schedule & Time Blocks */}
                <section className="w-full lg:flex-[1.4] space-y-2.5">
                  <h1 className="text-sm font-bold text-[#4f625f] mb-2">
                    {tab === "today"
                      ? `${t.upcomingAppointments} · ${todayHeading}`
                      : t.allAppointmentsHeading}
                  </h1>

                  {visibleAppointments.length === 0 && visibleBlocks.length === 0 ? (
                    <div className="sc-card p-6 text-center text-sm text-[#4f625f]">
                      {t.noAppointments}
                    </div>
                  ) : (
                    <>
                      {visibleAppointments.map((appt) => {
                        const isSelected = appt.id === selectedId;
                        const hasSummary = Boolean(summaryMap[appt.id]);
                        const checkedSummary = summaryMap[appt.id] !== undefined;
                        return (
                          <button
                            key={appt.id}
                            type="button"
                            onClick={() => setSelectedId(appt.id)}
                            className={`w-full text-start rounded-2xl border p-3.5 md:p-4 transition-colors flex items-center justify-between gap-3 ${
                              isSelected
                                ? "bg-[#e9f6f4] border-[#7cc7bd]"
                                : "bg-white border-[#dbe8e5] hover:border-[#b6d9d4]"
                            }`}
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 flex-wrap">
                                <span className="text-sm font-bold text-[#0b5c55]">
                                  {formatTime(appt.start_time, locale)}
                                </span>
                                <span className="text-xs text-[#4f625f]">
                                  {formatDateShort(appt.start_time, locale)}
                                </span>
                                <span className="text-sm font-bold text-[#10211f] truncate">
                                  {appt.patient_name || "—"}
                                </span>
                              </div>
                              {appt.reason && (
                                <div className="text-xs text-[#4f625f] mt-1 truncate" dir="auto">
                                  {appt.reason}
                                </div>
                              )}
                            </div>

                            <div className="shrink-0 flex items-center gap-1.5">
                              {appt.status === "cancelled" ? (
                                <span className="sc-chip-danger">{t.statusCancelled}</span>
                              ) : hasSummary ? (
                                <span className="sc-chip">
                                  <span className="hidden md:inline">{t.summaryReady}</span>
                                  <span className="md:hidden">{t.summaryShort}</span>
                                </span>
                              ) : checkedSummary ? (
                                <span className="sc-chip-warn">
                                  <span className="hidden md:inline">{t.summaryMissing}</span>
                                  <span className="md:hidden">{t.summaryMissingShort}</span>
                                </span>
                              ) : null}
                            </div>
                          </button>
                        );
                      })}

                      {visibleBlocks.map((blk) => (
                        <div
                          key={blk.id}
                          className="rounded-2xl border border-[#f4c9c3] bg-[#fde9e6] p-3.5 md:p-4 flex items-center justify-between gap-3"
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="text-sm font-bold text-[#7a1d14]">
                                {formatTime(blk.start_time, locale)} –{" "}
                                {formatTime(blk.end_time, locale)}
                              </span>
                              <span className="text-xs text-[#7a1d14]/80">
                                {formatDateShort(blk.start_time, locale)}
                              </span>
                              <span className="text-sm font-bold text-[#7a1d14]">
                                {t.blockedLabel}
                              </span>
                            </div>
                            {blk.reason && (
                              <div className="text-xs text-[#7a1d14] mt-1 truncate" dir="auto">
                                {blk.reason}
                              </div>
                            )}
                          </div>

                          <div className="shrink-0 flex items-center gap-2">
                            <span className="sc-chip-danger">{t.blockChip}</span>
                            <button
                              type="button"
                              onClick={() => handleDeleteBlock(blk.id)}
                              className="text-xs font-semibold text-[#b42318] hover:underline"
                            >
                              {t.deleteBlock}
                            </button>
                          </div>
                        </div>
                      ))}
                    </>
                  )}
                </section>

                {/* Right Column: Pre-visit Summary + Desktop Time Block Form */}
                <aside className="w-full lg:flex-1 space-y-4">
                  <div className="sc-card p-5">
                    <div className="flex items-center justify-between gap-2 mb-3">
                      <h2 className="text-[15px] font-bold text-[#10211f]">{t.preVisitTitle}</h2>
                      <span className="sc-chip inline-flex items-center gap-1">
                        <SparkleIcon size={12} />
                        <span>{t.aiBadge}</span>
                      </span>
                    </div>

                    {!selectedAppt ? (
                      <p className="text-sm text-[#4f625f] leading-relaxed">
                        {t.selectApptForSummary}
                      </p>
                    ) : (
                      <div className="space-y-3">
                        <div className="pb-2.5 border-b border-[#dbe8e5]">
                          <div className="font-bold text-sm text-[#10211f]">
                            {selectedAppt.patient_name || "—"}
                          </div>
                          <div className="text-xs text-[#4f625f] mt-0.5">
                            {formatDateShort(selectedAppt.start_time, locale)} ·{" "}
                            {formatTime(selectedAppt.start_time, locale)}
                          </div>
                        </div>

                        {selectedAppt.reason && (
                          <div>
                            <div className="text-xs font-semibold text-[#4f625f] mb-0.5">
                              {t.visitReason}
                            </div>
                            <div className="text-sm text-[#10211f]" dir="auto">
                              {selectedAppt.reason}
                            </div>
                          </div>
                        )}

                        <div>
                          <div className="text-xs font-semibold text-[#4f625f] mb-1">
                            {t.patientReported}
                          </div>
                          {selectedSummary ? (
                            <div
                              className="text-sm text-[#10211f] leading-relaxed whitespace-pre-wrap bg-[#fafdfc] border border-[#dbe8e5] rounded-xl p-3"
                              dir="auto"
                            >
                              {selectedSummary.summary_text}
                            </div>
                          ) : (
                            <div className="text-sm text-[#4f625f] bg-[#fafdfc] border border-[#dbe8e5] rounded-xl p-3">
                              {t.noSummaryYet}
                            </div>
                          )}
                        </div>

                        <p className="text-[11px] text-[#4f625f] pt-1 border-t border-[#dbe8e5]">
                          {t.summaryDisclaimer}
                        </p>
                      </div>
                    )}
                  </div>

                  {/* Desktop Time Block Card */}
                  <div className="sc-card p-5 hidden md:block">
                    <div className="flex items-center gap-2 mb-3">
                      <BlockCircleIcon size={16} />
                      <h2 className="text-[15px] font-bold text-[#10211f]">{t.timeBlockTitle}</h2>
                    </div>

                    <form onSubmit={handleCreateBlock} className="space-y-3">
                      <div>
                        <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                          {t.blockStart}
                        </label>
                        <input
                          type="datetime-local"
                          value={blockStart}
                          onChange={(e) => setBlockStart(e.target.value)}
                          required
                          className="sc-input w-full"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                          {t.blockEnd}
                        </label>
                        <input
                          type="datetime-local"
                          value={blockEnd}
                          onChange={(e) => setBlockEnd(e.target.value)}
                          required
                          className="sc-input w-full"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                          {t.blockReason}
                        </label>
                        <input
                          type="text"
                          value={blockReason}
                          onChange={(e) => setBlockReason(e.target.value)}
                          className="sc-input w-full"
                          dir="auto"
                        />
                      </div>
                      <button
                        type="submit"
                        disabled={blockBusy}
                        className="sc-btn w-full py-2.5 text-sm disabled:opacity-60"
                      >
                        {t.blockSubmit}
                      </button>
                    </form>
                  </div>
                </aside>
              </div>
            </>
          )}
        </main>
      </div>

      {/* Mobile Sticky New Block Button */}
      {tab !== "schedule" && (
        <div className="md:hidden fixed bottom-16 inset-x-4 z-20">
          <button
            type="button"
            onClick={() => setMobileBlockOpen(true)}
            className="sc-btn w-full py-3 text-sm shadow-md"
          >
            {t.newTimeBlockMobile}
          </button>
        </div>
      )}

      {/* Mobile Bottom Nav */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 h-14 bg-white border-t border-[#dbe8e5] grid grid-cols-4 z-20">
        <button
          type="button"
          onClick={() => setTab("today")}
          className={`flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${
            tab === "today" ? "text-[#0f766e]" : "text-[#4f625f]"
          }`}
        >
          <CalendarIcon size={18} />
          <span>{t.navDoctorTodayShort}</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("all")}
          className={`flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${
            tab === "all" ? "text-[#0f766e]" : "text-[#4f625f]"
          }`}
        >
          <ClockIcon size={18} />
          <span>{t.navDoctorAllShort}</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("schedule")}
          className={`flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${
            tab === "schedule" ? "text-[#0f766e]" : "text-[#4f625f]"
          }`}
        >
          <BlockCircleIcon size={18} />
          <span>{t.navDoctorScheduleShort}</span>
        </button>
        <Link
          href="/doctor/metrics"
          className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-semibold text-[#4f625f]"
        >
          <SparkleIcon size={18} />
          <span>{t.navDoctorMetricsShort}</span>
        </Link>
      </nav>

      {/* Mobile Time Block Modal */}
      {mobileBlockOpen && (
        <div className="fixed inset-0 z-40 bg-black/40 flex items-end md:items-center justify-center p-4">
          <div className="sc-card w-full max-w-md p-5">
            <div className="flex items-center justify-between mb-3">
              <h3 className="font-bold text-base">{t.timeBlockTitle}</h3>
              <button
                type="button"
                onClick={() => setMobileBlockOpen(false)}
                className="text-xs font-semibold text-[#4f625f]"
              >
                {t.close}
              </button>
            </div>
            <form onSubmit={handleCreateBlock} className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                  {t.blockStart}
                </label>
                <input
                  type="datetime-local"
                  value={blockStart}
                  onChange={(e) => setBlockStart(e.target.value)}
                  required
                  className="sc-input w-full"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                  {t.blockEnd}
                </label>
                <input
                  type="datetime-local"
                  value={blockEnd}
                  onChange={(e) => setBlockEnd(e.target.value)}
                  required
                  className="sc-input w-full"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-[#4f625f] mb-1">
                  {t.blockReason}
                </label>
                <input
                  type="text"
                  value={blockReason}
                  onChange={(e) => setBlockReason(e.target.value)}
                  className="sc-input w-full"
                  dir="auto"
                />
              </div>
              <button
                type="submit"
                disabled={blockBusy}
                className="sc-btn w-full py-2.5 text-sm disabled:opacity-60"
              >
                {t.blockSubmit}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

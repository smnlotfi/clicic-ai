"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ApiError,
  apiFetch,
  AppointmentOut,
  DoctorOut,
  SlotOut,
  streamChatMessage,
  UserResponse,
} from "@/lib/api";
import {
  formatDateHeading,
  formatDateShort,
  formatDateTime,
  formatTime,
  getDateKey,
} from "@/lib/format";
import { useLocale } from "@/components/LocaleProvider";
import { LanguageToggle } from "@/components/LanguageToggle";
import {
  CalendarIcon,
  ChatIcon,
  ClockIcon,
  PlusBrandIcon,
  StethoscopeIcon,
  WarningTriangleIcon,
} from "@/components/Icons";

type PatientTab = "chat" | "appointments" | "doctors";

interface ChatMsg {
  id: string;
  role: "user" | "assistant";
  content: string;
  emergency?: boolean;
}

export default function PatientPage() {
  const { t, locale } = useLocale();
  const router = useRouter();

  const [me, setMe] = useState<UserResponse | null>(null);
  const [activeTab, setActiveTab] = useState<PatientTab>("chat");
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [banner, setBanner] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  // Appointments & Doctors
  const [appointments, setAppointments] = useState<AppointmentOut[]>([]);
  const [doctors, setDoctors] = useState<DoctorOut[]>([]);
  const [nearestByDoctor, setNearestByDoctor] = useState<Record<string, SlotOut | null>>({});

  // Doctors tab state
  const [searchDoc, setSearchDoc] = useState("");
  const [selectedSpecialty, setSelectedSpecialty] = useState<string>("__ALL__");
  const [selectedDoctorId, setSelectedDoctorId] = useState<string | null>(null);
  const [doctorSlots, setDoctorSlots] = useState<SlotOut[]>([]);
  const [slotsLoading, setSlotsLoading] = useState(false);
  const [selectedDateKey, setSelectedDateKey] = useState<string | null>(null);
  const [selectedSlot, setSelectedSlot] = useState<SlotOut | null>(null);
  const [bookingReason, setBookingReason] = useState("");
  const [bookingBusy, setBookingBusy] = useState(false);

  // Reschedule modal state
  const [rescheduleTarget, setRescheduleTarget] = useState<AppointmentOut | null>(null);
  const [rescheduleSlots, setRescheduleSlots] = useState<SlotOut[]>([]);
  const [rescheduleDateKey, setRescheduleDateKey] = useState<string | null>(null);
  const [rescheduleSelectedSlot, setRescheduleSelectedSlot] = useState<SlotOut | null>(null);
  const [rescheduleBusy, setRescheduleBusy] = useState(false);

  // Chat state
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [streamingStage, setStreamingStage] = useState<string | null>(null);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const doctorMap = useMemo(() => {
    const m: Record<string, DoctorOut> = {};
    for (const d of doctors) m[d.id] = d;
    return m;
  }, [doctors]);

  const loadAppointments = useCallback(async () => {
    const appts = await apiFetch<AppointmentOut[]>("/appointments");
    setAppointments(appts);
  }, []);

  const loadDoctorSlots = useCallback(async (doctorId: string) => {
    setSlotsLoading(true);
    setSelectedSlot(null);
    try {
      const from = new Date();
      const to = new Date(from.getTime() + 7 * 24 * 3600 * 1000);
      const slots = await apiFetch<SlotOut[]>(
        `/doctors/${doctorId}/availability?from_dt=${encodeURIComponent(
          from.toISOString(),
        )}&to_dt=${encodeURIComponent(to.toISOString())}`,
      );
      setDoctorSlots(slots);
      if (slots.length > 0) {
        setSelectedDateKey(getDateKey(slots[0].start_time));
      } else {
        setSelectedDateKey(null);
      }
      setNearestByDoctor((prev) => ({ ...prev, [doctorId]: slots[0] || null }));
    } catch {
      setDoctorSlots([]);
      setSelectedDateKey(null);
    } finally {
      setSlotsLoading(false);
    }
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const user = await apiFetch<UserResponse>("/auth/me");
        if (user.role !== "patient") {
          router.replace("/doctor");
          return;
        }
        setMe(user);
        const [appts, docs] = await Promise.all([
          apiFetch<AppointmentOut[]>("/appointments"),
          apiFetch<DoctorOut[]>("/doctors"),
        ]);
        setAppointments(appts);
        setDoctors(docs);
        if (docs.length > 0) {
          setSelectedDoctorId(docs[0].id);
          // Fetch nearest slot preview for each doctor (first 7 days)
          const from = new Date();
          const to = new Date(from.getTime() + 7 * 24 * 3600 * 1000);
          await Promise.all(
            docs.map(async (d, idx) => {
              try {
                const s = await apiFetch<SlotOut[]>(
                  `/doctors/${d.id}/availability?from_dt=${encodeURIComponent(
                    from.toISOString(),
                  )}&to_dt=${encodeURIComponent(to.toISOString())}`,
                );
                setNearestByDoctor((prev) => ({ ...prev, [d.id]: s[0] || null }));
                if (idx === 0) {
                  setDoctorSlots(s);
                  setSelectedDateKey(s[0] ? getDateKey(s[0].start_time) : null);
                }
              } catch {
                // ignore
              }
            }),
          );
        }
      } catch {
        router.replace("/login");
      }
    })();
  }, [router]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingStage]);

  async function handleLogout() {
    await apiFetch("/auth/logout", { method: "POST" }).catch(() => {});
    router.push("/login");
  }

  async function sendChatText(textToSend: string) {
    const trimmed = textToSend.trim();
    if (!trimmed || streamingStage) return;
    setBanner(null);
    const streamId = `stream-${Date.now()}`;
    const userMsg: ChatMsg = {
      id: `u-${Date.now()}`,
      role: "user",
      content: trimmed,
    };
    setMessages((prev) => [...prev, userMsg]);
    setChatInput("");
    setStreamingStage("thinking");

    try {
      const final = await streamChatMessage(
        { conversation_id: conversationId, text: trimmed },
        (stage) => setStreamingStage(stage),
        (delta) => {
          setMessages((prev) => {
            const exists = prev.some((m) => m.id === streamId);
            if (!exists) {
              return [...prev, { id: streamId, role: "assistant", content: delta }];
            }
            return prev.map((m) =>
              m.id === streamId ? { ...m, content: m.content + delta } : m,
            );
          });
        },
      );
      setConversationId(final.conversation_id);
      setMessages((prev) => {
        const hasStream = prev.some((m) => m.id === streamId);
        const finalMsg: ChatMsg = {
          id: final.run_id || streamId,
          role: "assistant",
          content: final.reply,
          emergency: final.emergency,
        };
        if (hasStream) {
          return prev.map((m) => (m.id === streamId ? finalMsg : m));
        }
        return [...prev, finalMsg];
      });
      await loadAppointments();
    } catch (err) {
      const msg =
        err instanceof ApiError && err.status === 429
          ? t.rateLimited
          : err instanceof Error
            ? err.message
            : "Error";
      setBanner({ type: "err", text: msg });
    } finally {
      setStreamingStage(null);
    }
  }

  async function handleSendChat(e: React.FormEvent) {
    e.preventDefault();
    await sendChatText(chatInput);
  }

  async function handleDirectBook() {
    if (!selectedDoctorId || !selectedSlot) return;
    setBookingBusy(true);
    setBanner(null);
    try {
      await apiFetch("/appointments", {
        method: "POST",
        headers: {
          "Idempotency-Key": `web-${Date.now()}-${Math.random().toString(36).slice(2)}`,
        },
        body: JSON.stringify({
          doctor_id: selectedDoctorId,
          start_time: selectedSlot.start_time,
          reason: bookingReason.trim() || null,
        }),
      });
      setBanner({ type: "ok", text: t.bookingSuccess });
      setSelectedSlot(null);
      setBookingReason("");
      await Promise.all([loadAppointments(), loadDoctorSlots(selectedDoctorId)]);
      setActiveTab("appointments");
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setBookingBusy(false);
    }
  }

  async function handleContinueWithAssistant() {
    if (!selectedDoctorId || !selectedSlot) return;
    const doc = doctorMap[selectedDoctorId];
    const when = formatDateTime(selectedSlot.start_time, locale);
    const prompt =
      locale === "fa"
        ? `می‌خواهم با ${doc?.full_name || ""} برای زمان ${when} نوبت رزرو کنم.`
        : `I would like to book an appointment with ${doc?.full_name || ""} at ${when}.`;
    setActiveTab("chat");
    await sendChatText(prompt);
  }

  async function handleCancelAppointment(apptId: string) {
    if (!window.confirm(t.confirmCancel)) return;
    setBanner(null);
    try {
      await apiFetch(`/appointments/${apptId}`, { method: "DELETE" });
      setBanner({ type: "ok", text: t.cancelSuccess });
      await loadAppointments();
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Error",
      });
    }
  }

  async function openRescheduleModal(appt: AppointmentOut) {
    setRescheduleTarget(appt);
    setRescheduleSelectedSlot(null);
    const from = new Date();
    const to = new Date(from.getTime() + 7 * 24 * 3600 * 1000);
    try {
      const slots = await apiFetch<SlotOut[]>(
        `/doctors/${appt.doctor_id}/availability?from_dt=${encodeURIComponent(
          from.toISOString(),
        )}&to_dt=${encodeURIComponent(to.toISOString())}`,
      );
      setRescheduleSlots(slots);
      setRescheduleDateKey(slots[0] ? getDateKey(slots[0].start_time) : null);
    } catch {
      setRescheduleSlots([]);
      setRescheduleDateKey(null);
    }
  }

  async function handleConfirmReschedule() {
    if (!rescheduleTarget || !rescheduleSelectedSlot) return;
    setRescheduleBusy(true);
    setBanner(null);
    try {
      await apiFetch(`/appointments/${rescheduleTarget.id}`, {
        method: "PATCH",
        body: JSON.stringify({ start_time: rescheduleSelectedSlot.start_time }),
      });
      setRescheduleTarget(null);
      setBanner({ type: "ok", text: t.rescheduleSuccess });
      await loadAppointments();
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setRescheduleBusy(false);
    }
  }

  const upcomingBooked = useMemo(
    () => appointments.filter((a) => a.status === "booked"),
    [appointments],
  );

  const specialties = useMemo(() => {
    const set = new Set<string>();
    for (const d of doctors) {
      if (d.specialty) set.add(d.specialty);
    }
    return Array.from(set);
  }, [doctors]);

  const filteredDoctors = useMemo(() => {
    const q = searchDoc.trim().toLowerCase();
    return doctors.filter((d) => {
      if (selectedSpecialty !== "__ALL__" && d.specialty !== selectedSpecialty) {
        return false;
      }
      if (!q) return true;
      return (
        d.full_name.toLowerCase().includes(q) ||
        d.specialty.toLowerCase().includes(q)
      );
    });
  }, [doctors, searchDoc, selectedSpecialty]);

  const slotsByDate = useMemo(() => {
    const groups: { key: string; label: string; slots: SlotOut[] }[] = [];
    const idxMap: Record<string, number> = {};
    for (const s of doctorSlots) {
      const k = getDateKey(s.start_time);
      if (idxMap[k] === undefined) {
        idxMap[k] = groups.length;
        groups.push({ key: k, label: formatDateShort(s.start_time, locale), slots: [] });
      }
      groups[idxMap[k]].slots.push(s);
    }
    return groups;
  }, [doctorSlots, locale]);

  const visibleSlots = useMemo(() => {
    if (!selectedDateKey) return [];
    return slotsByDate.find((g) => g.key === selectedDateKey)?.slots || [];
  }, [slotsByDate, selectedDateKey]);

  const rescheduleByDate = useMemo(() => {
    const groups: { key: string; label: string; slots: SlotOut[] }[] = [];
    const idxMap: Record<string, number> = {};
    for (const s of rescheduleSlots) {
      const k = getDateKey(s.start_time);
      if (idxMap[k] === undefined) {
        idxMap[k] = groups.length;
        groups.push({ key: k, label: formatDateShort(s.start_time, locale), slots: [] });
      }
      groups[idxMap[k]].slots.push(s);
    }
    return groups;
  }, [rescheduleSlots, locale]);

  const activeRescheduleSlots = useMemo(() => {
    if (!rescheduleDateKey) return [];
    return rescheduleByDate.find((g) => g.key === rescheduleDateKey)?.slots || [];
  }, [rescheduleByDate, rescheduleDateKey]);

  const selectedDoctor = selectedDoctorId ? doctorMap[selectedDoctorId] : null;

  const navItems = (
    <nav className="flex flex-col gap-1.5" aria-label="Primary navigation">
      <button
        type="button"
        onClick={() => {
          setActiveTab("chat");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          activeTab === "chat"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <ChatIcon size={18} />
        <span>{t.navChat}</span>
      </button>
      <button
        type="button"
        onClick={() => {
          setActiveTab("appointments");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          activeTab === "appointments"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <span className="flex items-center gap-3">
          <CalendarIcon size={18} />
          <span>{t.navAppointments}</span>
        </span>
        {upcomingBooked.length > 0 && (
          <span className="inline-flex items-center justify-center rounded-full bg-[#0f766e] text-white text-[11px] px-1.5 min-w-[20px] h-5">
            {upcomingBooked.length}
          </span>
        )}
      </button>
      <button
        type="button"
        onClick={() => {
          setActiveTab("doctors");
          setMobileSidebarOpen(false);
        }}
        className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm transition text-start ${
          activeTab === "doctors"
            ? "bg-[#d8f1ed] text-[#0b5c55] font-bold"
            : "text-[#4f625f] hover:bg-[#f3f8f7]"
        }`}
      >
        <StethoscopeIcon size={18} />
        <span>{t.navDoctors}</span>
      </button>
    </nav>
  );

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-[#f3f8f7] pb-20 md:pb-0">
      {/* Desktop Sidebar */}
      <aside className="hidden md:flex w-64 shrink-0 bg-white border-e border-[#dbe8e5] flex-col justify-between p-4 sticky top-0 h-screen z-20">
        <div className="space-y-6">
          <div className="flex items-center gap-2.5 px-1">
            <span className="w-9 h-9 rounded-[10px] bg-[#0f766e] text-white grid place-items-center shrink-0">
              <PlusBrandIcon />
            </span>
            <div className="min-w-0">
              <b className="text-[16px] text-[#10211f] block truncate">{t.brand}</b>
              <span className="text-[11px] text-[#4f625f] block">{t.patientPortal}</span>
            </div>
          </div>
          {navItems}
        </div>

        <div className="pt-4 border-t border-[#dbe8e5] space-y-3">
          <div className="flex items-center justify-between gap-2">
            <LanguageToggle />
          </div>
          {me && (
            <div className="text-xs font-semibold text-[#10211f] truncate px-1">
              {me.full_name}
            </div>
          )}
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
                  <span className="w-8 h-8 rounded-[9px] bg-[#0f766e] text-white grid place-items-center">
                    <PlusBrandIcon size={17} />
                  </span>
                  <b className="text-[15px] text-[#10211f]">{t.brand}</b>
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
              {me && (
                <div className="text-xs font-semibold text-[#10211f] truncate">
                  {me.full_name}
                </div>
              )}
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
        <header className="flex md:hidden h-14 bg-white border-b border-[#dbe8e5] items-center justify-between px-4 sticky top-0 z-20">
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
            <b className="text-[15px] text-[#10211f]">{t.brand}</b>
          </div>
          <div className="flex items-center gap-2">
            <LanguageToggle compact />
          </div>
        </header>

      {/* Feedback Banner */}
      {banner && (
        <div className="px-4 md:px-6 pt-3">
          <div
            className={`rounded-xl px-4 py-2.5 text-sm border flex items-center justify-between ${
              banner.type === "ok"
                ? "bg-[#d8f1ed] border-[#7cc7bd] text-[#0b5c55]"
                : "bg-[#fde9e6] border-[#e9a79f] text-[#a3261b]"
            }`}
          >
            <span>{banner.text}</span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="text-xs font-semibold underline"
            >
              {t.close}
            </button>
          </div>
        </div>
      )}

      {/* TAB 1: CHAT */}
      {activeTab === "chat" && (
        <main className="flex-1 p-3 md:p-6 flex gap-5 max-w-[1400px] w-full mx-auto min-h-0">
          {/* Chat Panel */}
          <section className="sc-card flex-1 flex flex-col overflow-hidden bg-[#fafdfc] min-h-[calc(100vh-150px)] md:min-h-[680px]">
            <div className="px-4 md:px-5 py-3.5 bg-white border-b border-[#dbe8e5] flex items-center justify-between">
              <b className="text-base text-[#10211f]">{t.chatTitle}</b>
              <span className="sc-chip text-xs">{t.chatOnline}</span>
            </div>

            <div className="flex-1 p-4 md:p-5 flex flex-col gap-3.5 overflow-y-auto">
              {messages.length === 0 && (
                <div className="my-auto mx-auto max-w-md text-center space-y-4 py-6">
                  <div className="w-12 h-12 mx-auto rounded-2xl bg-[#d8f1ed] text-[#0f766e] grid place-items-center">
                    <ChatIcon size={22} />
                  </div>
                  <div className="space-y-1.5">
                    <h2 className="text-base font-bold text-[#10211f]">{t.chatEmptyTitle}</h2>
                    <p className="text-xs text-[#4f625f] leading-relaxed">
                      {t.chatEmptySubtitle}
                    </p>
                  </div>
                  <div className="flex flex-wrap justify-center gap-2">
                    {t.quickPrompts.map((qp) => (
                      <button
                        key={qp}
                        type="button"
                        onClick={() => sendChatText(qp)}
                        className="px-3.5 py-2 rounded-full bg-white border border-[#b6d9d4] text-[#0b5c55] text-xs font-semibold hover:bg-[#d8f1ed] transition"
                      >
                        {qp}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {messages.map((m) => (
                <React.Fragment key={m.id}>
                  {m.emergency ? (
                    <div className="self-start max-w-[92%] md:max-w-[78%] rounded-2xl bg-[#fde9e6] border border-[#e9a79f] p-4 space-y-2.5">
                      <div className="flex items-center gap-2 text-[#7a1d14] font-bold text-sm">
                        <WarningTriangleIcon />
                        <span>{t.emergencyTitle}</span>
                      </div>
                      <p dir="auto" className="text-sm text-[#5c1812] leading-relaxed whitespace-pre-wrap">
                        {m.content || t.emergencyFallbackText}
                      </p>
                      <a
                        href="tel:115"
                        className="inline-flex items-center justify-center rounded-xl bg-[#b42318] text-white font-semibold text-sm px-4 min-h-[42px] no-underline hover:opacity-95"
                      >
                        {t.emergencyCallBtn}
                      </a>
                    </div>
                  ) : (
                    <div
                      dir="auto"
                      className={`max-w-[85%] md:max-w-[78%] px-4 py-3 rounded-2xl text-sm leading-[1.9] whitespace-pre-wrap ${
                        m.role === "user"
                          ? "self-end bg-[#0f766e] text-white"
                          : "self-start bg-white border border-[#dbe8e5] text-[#10211f]"
                      }`}
                    >
                      {m.content}
                    </div>
                  )}
                </React.Fragment>
              ))}

              {streamingStage && (
                <div className="self-start bg-white border border-[#dbe8e5] rounded-2xl px-4 py-2.5 text-xs text-[#4f625f]">
                  {t.chatSending} ({streamingStage})
                </div>
              )}
              <div ref={chatEndRef} />
            </div>

            <form
              onSubmit={handleSendChat}
              className="p-3 md:p-4 bg-white border-t border-[#dbe8e5] space-y-2"
            >
              <div className="flex gap-2.5 items-center">
                <input
                  type="text"
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  placeholder={t.chatPlaceholder}
                  disabled={Boolean(streamingStage)}
                  className="sc-input flex-1"
                />
                <button
                  type="submit"
                  disabled={Boolean(streamingStage) || !chatInput.trim()}
                  className="sc-btn px-5 shrink-0"
                >
                  {t.chatSend}
                </button>
              </div>
              <p className="text-xs text-[#4f625f]">{t.chatDisclaimer}</p>
            </form>
          </section>

          {/* Desktop Right Sidebar */}
          <aside className="hidden lg:flex w-[360px] flex-col gap-4 shrink-0">
            <section className="sc-card p-[18px] space-y-3">
              <h2 className="text-[15px] font-bold text-[#10211f]">
                {t.myAppointmentsTitle}
              </h2>

              {upcomingBooked.length === 0 ? (
                <p className="text-xs text-[#4f625f]">{t.noAppointments}</p>
              ) : (
                <div className="space-y-3">
                  {upcomingBooked.slice(0, 3).map((a) => {
                    const doc = doctorMap[a.doctor_id];
                    return (
                      <div
                        key={a.id}
                        className="rounded-xl border border-[#dbe8e5] p-3.5 space-y-2.5 bg-white"
                      >
                        <div className="flex justify-between items-start gap-2">
                          <div>
                            <b className="text-sm text-[#10211f] block">
                              {a.doctor_name || doc?.full_name || "Doctor"}
                            </b>
                            {doc?.specialty && (
                              <span className="text-xs text-[#4f625f]">{doc.specialty}</span>
                            )}
                          </div>
                          <span className="sc-chip text-xs">{t.statusBooked}</span>
                        </div>
                        <div className="flex items-center gap-1.5 text-[13px] text-[#4f625f]">
                          <CalendarIcon />
                          <span>{formatDateTime(a.start_time, locale)}</span>
                        </div>
                        <div className="flex gap-2">
                          <button
                            type="button"
                            onClick={() => openRescheduleModal(a)}
                            className="sc-btn-ghost flex-1 min-h-[36px]"
                          >
                            {t.reschedule}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleCancelAppointment(a.id)}
                            className="sc-btn-ghost flex-1 min-h-[36px] text-[#b42318] border-[#f4c9c3] hover:bg-[#fde9e6] hover:border-[#e9a79f]"
                          >
                            {t.cancel}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              <button
                type="button"
                onClick={() => setActiveTab("doctors")}
                className="sc-btn w-full"
              >
                {t.bookOtherDoctor}
              </button>
            </section>

            <section className="sc-card p-[18px] space-y-2">
              <h2 className="text-[15px] font-bold text-[#10211f]">{t.clinicInfoTitle}</h2>
              <div className="text-[13px] leading-[1.85] text-[#4f625f] space-y-1">
                <p>
                  <strong className="text-[#10211f]">{t.clinicHoursLabel}</strong>{" "}
                  {t.clinicHoursValue}
                </p>
                <p>
                  <strong className="text-[#10211f]">{t.clinicPhoneLabel}</strong>{" "}
                  <span dir="ltr">{t.clinicPhoneValue}</span>
                </p>
                <p>
                  <strong className="text-[#10211f]">{t.clinicAddressLabel}</strong>{" "}
                  {t.clinicAddressValue}
                </p>
                <p>
                  <strong className="text-[#10211f]">{t.clinicPolicyLabel}</strong>{" "}
                  {t.clinicPolicyValue}
                </p>
              </div>
            </section>
          </aside>
        </main>
      )}

      {/* TAB 2: MY APPOINTMENTS */}
      {activeTab === "appointments" && (
        <main className="flex-1 p-4 md:p-6 max-w-4xl w-full mx-auto space-y-5">
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-bold text-[#10211f]">{t.myAppointmentsTitle}</h1>
            <button
              type="button"
              onClick={() => setActiveTab("doctors")}
              className="sc-btn min-h-[40px]"
            >
              {t.bookOtherDoctor}
            </button>
          </div>

          {appointments.length === 0 ? (
            <div className="sc-card p-8 text-center text-sm text-[#4f625f]">
              {t.noAppointments}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {appointments.map((a) => {
                const doc = doctorMap[a.doctor_id];
                const isBooked = a.status === "booked";
                return (
                  <div key={a.id} className="sc-card p-5 space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <b className="text-base text-[#10211f] block">
                          {a.doctor_name || doc?.full_name || "Doctor"}
                        </b>
                        {doc?.specialty && (
                          <span className="text-xs text-[#4f625f]">{doc.specialty}</span>
                        )}
                      </div>
                      <span
                        className={`sc-chip text-xs ${
                          isBooked
                            ? ""
                            : a.status === "cancelled"
                              ? "sc-chip-danger"
                              : "sc-chip-warn"
                        }`}
                      >
                        {isBooked
                          ? t.statusBooked
                          : a.status === "cancelled"
                            ? t.statusCancelled
                            : t.statusCompleted}
                      </span>
                    </div>

                    <div className="flex items-center gap-1.5 text-sm text-[#4f625f]">
                      <CalendarIcon />
                      <span>{formatDateTime(a.start_time, locale)}</span>
                    </div>

                    {a.reason && (
                      <p className="text-xs text-[#4f625f] bg-[#f3f8f7] rounded-lg px-3 py-2">
                        {t.confirmReason}: {a.reason}
                      </p>
                    )}

                    {isBooked && (
                      <div className="flex gap-2 pt-1">
                        <button
                          type="button"
                          onClick={() => openRescheduleModal(a)}
                          className="sc-btn-ghost flex-1"
                        >
                          {t.reschedule}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleCancelAppointment(a.id)}
                          className="sc-btn-ghost flex-1 text-[#b42318] border-[#f4c9c3] hover:bg-[#fde9e6]"
                        >
                          {t.cancel}
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </main>
      )}

      {/* TAB 3: CHOOSE DOCTOR */}
      {activeTab === "doctors" && (
        <main className="flex-1 p-4 md:p-6 max-w-6xl w-full mx-auto space-y-5">
          <div>
            <h1 className="text-[22px] font-bold text-[#10211f]">{t.chooseDoctorTitle}</h1>
            <p className="text-[13px] text-[#4f625f] mt-1">{t.chooseDoctorSubtitle}</p>
          </div>

          {/* Search & Specialty Filter Chips */}
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex-1 min-w-[230px]">
              <input
                type="search"
                value={searchDoc}
                onChange={(e) => setSearchDoc(e.target.value)}
                placeholder={t.searchDoctorPlaceholder}
                aria-label={t.searchDoctorPlaceholder}
                className="sc-input"
              />
            </div>

            <button
              type="button"
              onClick={() => setSelectedSpecialty("__ALL__")}
              className={`sc-chip min-h-[36px] px-4 cursor-pointer transition ${
                selectedSpecialty === "__ALL__"
                  ? "bg-[#d8f1ed] text-[#0b5c55] font-semibold"
                  : "bg-white border border-[#b6d9d4] text-[#4f625f]"
              }`}
            >
              {t.allSpecialties}
            </button>
            {specialties.map((sp) => (
              <button
                key={sp}
                type="button"
                onClick={() => setSelectedSpecialty(sp)}
                className={`sc-chip min-h-[36px] px-4 cursor-pointer transition ${
                  selectedSpecialty === sp
                    ? "bg-[#d8f1ed] text-[#0b5c55] font-semibold"
                    : "bg-white border border-[#b6d9d4] text-[#4f625f]"
                }`}
              >
                {sp}
              </button>
            ))}
          </div>

          {/* 3-Column Doctor Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {filteredDoctors.map((doc) => {
              const isSelected = doc.id === selectedDoctorId;
              const nearest = nearestByDoctor[doc.id];
              const initial = doc.full_name.replace(/^(دکتر|Dr\.?)\s+/i, "").slice(0, 1) || "د";

              return (
                <div
                  key={doc.id}
                  className={`sc-card p-[18px] flex flex-col gap-3 transition ${
                    isSelected ? "border-[#0f766e] shadow-[0_0_0_2px_#cbe9e4]" : ""
                  }`}
                >
                  <div className="flex items-center gap-3">
                    <span className="w-[52px] h-[52px] rounded-full bg-[#d8f1ed] text-[#0b5c55] grid place-items-center font-bold text-lg shrink-0">
                      {initial}
                    </span>
                    <div>
                      <b className="text-[15px] text-[#10211f] block">{doc.full_name}</b>
                      <span className="text-[13px] text-[#4f625f]">{doc.specialty}</span>
                    </div>
                  </div>

                  <span className="sc-chip self-start">
                    <ClockIcon />
                    {nearest
                      ? `${t.nearestSlot} ${formatDateShort(nearest.start_time, locale)} ${formatTime(
                          nearest.start_time,
                          locale,
                        )}`
                      : t.noSlotsChip}
                  </span>

                  <button
                    type="button"
                    onClick={() => {
                      setSelectedDoctorId(doc.id);
                      loadDoctorSlots(doc.id);
                    }}
                    className={isSelected ? "sc-btn w-full" : "sc-btn-ghost w-full min-h-[44px]"}
                  >
                    {isSelected ? t.selectedBtn : t.viewSlotsBtn}
                  </button>
                </div>
              );
            })}
          </div>

          {/* Available Slots Panel */}
          <section className="sc-card p-5 space-y-4">
            <b className="text-base text-[#10211f] block">
              {selectedDoctor
                ? `${t.availableSlotsFor} ${selectedDoctor.full_name}`
                : t.selectDoctorPrompt}
            </b>

            {slotsLoading ? (
              <p className="text-sm text-[#4f625f]">{t.loading}</p>
            ) : slotsByDate.length === 0 ? (
              <p className="text-sm text-[#4f625f]">{t.noSlotsAvailable}</p>
            ) : (
              <>
                <div className="flex gap-2 flex-wrap">
                  {slotsByDate.map((g) => (
                    <button
                      key={g.key}
                      type="button"
                      onClick={() => {
                        setSelectedDateKey(g.key);
                        setSelectedSlot(null);
                      }}
                      className={`sc-chip cursor-pointer transition ${
                        selectedDateKey === g.key
                          ? "bg-[#d8f1ed] text-[#0b5c55] font-semibold"
                          : "bg-[#eef5f4] text-[#4f625f]"
                      }`}
                    >
                      {g.label}
                    </button>
                  ))}
                </div>

                <div className="flex gap-2 flex-wrap">
                  {visibleSlots.map((slot) => {
                    const active = selectedSlot?.start_time === slot.start_time;
                    return (
                      <button
                        key={slot.start_time}
                        type="button"
                        onClick={() => setSelectedSlot(slot)}
                        className={`sc-slot ${active ? "sc-slot-active" : ""}`}
                      >
                        {formatTime(slot.start_time, locale)}
                      </button>
                    );
                  })}
                </div>

                {selectedSlot && selectedDoctor && (
                  <div className="rounded-2xl bg-white border border-[#7cc7bd] p-4 space-y-3">
                    <div className="flex items-center justify-between">
                      <b className="text-[15px] text-[#0b5c55]">{t.confirmCardTitle}</b>
                      <span className="text-xs text-[#4f625f]">{t.confirmNote}</span>
                    </div>

                    <div className="grid grid-cols-[90px_1fr] gap-y-2 text-sm">
                      <span className="text-[#4f625f]">{t.confirmDoctor}</span>
                      <b>{selectedDoctor.full_name}</b>
                      <span className="text-[#4f625f]">{t.confirmTime}</span>
                      <b>{formatDateTime(selectedSlot.start_time, locale)}</b>
                    </div>

                    <input
                      type="text"
                      value={bookingReason}
                      onChange={(e) => setBookingReason(e.target.value)}
                      placeholder={t.confirmReasonPlaceholder}
                      className="sc-input"
                    />

                    <div className="flex flex-wrap gap-2.5 justify-end">
                      <button
                        type="button"
                        onClick={handleContinueWithAssistant}
                        className="sc-btn-ghost min-h-[44px]"
                      >
                        {t.continueWithAssistant}
                      </button>
                      <button
                        type="button"
                        disabled={bookingBusy}
                        onClick={handleDirectBook}
                        className="sc-btn"
                      >
                        {bookingBusy ? t.loading : t.confirmBtn}
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}
          </section>
        </main>
      )}

      </div>

      {/* Mobile Sticky Bottom Nav */}
      <nav
        className="md:hidden fixed bottom-0 inset-x-0 h-16 bg-white border-t border-[#dbe8e5] grid grid-cols-3 z-20"
        aria-label="Mobile navigation"
      >
        <button
          type="button"
          onClick={() => setActiveTab("chat")}
          className={`flex flex-col items-center justify-center gap-1 text-[11px] ${
            activeTab === "chat" ? "text-[#0f766e] font-bold" : "text-[#4f625f]"
          }`}
        >
          <ChatIcon size={20} />
          <span>{t.navChatShort}</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("appointments")}
          className={`flex flex-col items-center justify-center gap-1 text-[11px] ${
            activeTab === "appointments" ? "text-[#0f766e] font-bold" : "text-[#4f625f]"
          }`}
        >
          <CalendarIcon size={20} />
          <span>{t.navAppointmentsShort}</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("doctors")}
          className={`flex flex-col items-center justify-center gap-1 text-[11px] ${
            activeTab === "doctors" ? "text-[#0f766e] font-bold" : "text-[#4f625f]"
          }`}
        >
          <StethoscopeIcon size={20} />
          <span>{t.navDoctorsShort}</span>
        </button>
      </nav>

      {/* Reschedule Modal */}
      {rescheduleTarget && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="sc-card max-w-lg w-full p-5 space-y-4 shadow-xl">
            <div className="flex items-center justify-between">
              <b className="text-base text-[#10211f]">
                {t.reschedule} —{" "}
                {rescheduleTarget.doctor_name ||
                  doctorMap[rescheduleTarget.doctor_id]?.full_name ||
                  ""}
              </b>
              <button
                type="button"
                onClick={() => setRescheduleTarget(null)}
                className="text-sm text-[#4f625f] hover:text-[#10211f]"
              >
                {t.close}
              </button>
            </div>

            {rescheduleByDate.length === 0 ? (
              <p className="text-sm text-[#4f625f]">{t.noSlotsAvailable}</p>
            ) : (
              <>
                <div className="flex gap-2 flex-wrap">
                  {rescheduleByDate.map((g) => (
                    <button
                      key={g.key}
                      type="button"
                      onClick={() => {
                        setRescheduleDateKey(g.key);
                        setRescheduleSelectedSlot(null);
                      }}
                      className={`sc-chip cursor-pointer ${
                        rescheduleDateKey === g.key
                          ? "bg-[#d8f1ed] text-[#0b5c55] font-semibold"
                          : "bg-[#eef5f4] text-[#4f625f]"
                      }`}
                    >
                      {g.label}
                    </button>
                  ))}
                </div>

                <div className="flex gap-2 flex-wrap max-h-52 overflow-y-auto">
                  {activeRescheduleSlots.map((s) => (
                    <button
                      key={s.start_time}
                      type="button"
                      onClick={() => setRescheduleSelectedSlot(s)}
                      className={`sc-slot ${
                        rescheduleSelectedSlot?.start_time === s.start_time
                          ? "sc-slot-active"
                          : ""
                      }`}
                    >
                      {formatTime(s.start_time, locale)}
                    </button>
                  ))}
                </div>
              </>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setRescheduleTarget(null)}
                className="sc-btn-ghost"
              >
                {t.close}
              </button>
              <button
                type="button"
                disabled={!rescheduleSelectedSlot || rescheduleBusy}
                onClick={handleConfirmReschedule}
                className="sc-btn"
              >
                {rescheduleBusy ? t.loading : t.save}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

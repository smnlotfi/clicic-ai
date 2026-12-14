"use client";

import { useEffect, useState } from "react";
import { LanguageToggle } from "@/components/LanguageToggle";
import { dictionary, Locale } from "@/lib/i18n";

export default function HomePage() {
  const [locale, setLocale] = useState<Locale>("fa");
  const [health, setHealth] = useState<string | null>(null);
  const t = dictionary[locale];

  useEffect(() => {
    const saved = window.localStorage.getItem("clinic_locale") as Locale | null;
    if (saved === "fa" || saved === "en") setLocale(saved);
  }, []);

  const handleLocaleChange = (next: Locale) => {
    setLocale(next);
    window.localStorage.setItem("clinic_locale", next);
  };

  const checkHealth = async () => {
    try {
      const res = await fetch("/api/health/ready");
      setHealth(res.ok ? t.healthy : t.unhealthy);
    } catch {
      setHealth(t.unhealthy);
    }
  };

  return (
    <div dir={locale === "fa" ? "rtl" : "ltr"} className="min-h-screen flex flex-col">
      <header className="border-b border-slate-200 bg-white px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="h-9 w-9 rounded-lg bg-clinic-700 text-white flex items-center justify-center font-bold">
            SC
          </div>
          <span className="font-semibold text-lg">{t.appName}</span>
        </div>
        <LanguageToggle locale={locale} onChange={handleLocaleChange} />
      </header>

      <main className="flex-1 flex items-center justify-center p-6">
        <div className="max-w-lg w-full rounded-2xl border border-slate-200 bg-white p-8 shadow-sm text-center space-y-5">
          <h1 className="text-2xl font-bold text-slate-900">{t.appName}</h1>
          <p className="text-slate-600 text-sm">{t.subtitle}</p>
          <div className="rounded-lg bg-clinic-50 text-clinic-800 px-4 py-2 text-sm font-medium">
            {t.phaseStatus}
          </div>
          <button
            type="button"
            onClick={checkHealth}
            className="rounded-lg bg-clinic-700 px-5 py-2.5 text-sm font-medium text-white hover:bg-clinic-800 transition"
          >
            {t.checkHealth}
          </button>
          {health && <p className="text-sm font-medium text-slate-700">{health}</p>}
        </div>
      </main>
    </div>
  );
}

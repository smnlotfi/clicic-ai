"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { dictionary, Locale } from "@/lib/i18n";

interface LocaleContextValue {
  locale: Locale;
  setLocale: (next: Locale) => void;
  t: (typeof dictionary)[Locale];
  dir: "rtl" | "ltr";
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

export function LocaleProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>("fa");

  useEffect(() => {
    const saved = window.localStorage.getItem("clinic_locale") as Locale | null;
    if (saved === "fa" || saved === "en") {
      setLocaleState(saved);
    }
  }, []);

  const dir = locale === "fa" ? "rtl" : "ltr";

  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = dir;
  }, [locale, dir]);

  const setLocale = (next: Locale) => {
    setLocaleState(next);
    window.localStorage.setItem("clinic_locale", next);
  };

  return (
    <LocaleContext.Provider value={{ locale, setLocale, t: dictionary[locale], dir }}>
      <div dir={dir} lang={locale} className="min-h-screen flex flex-col">
        {children}
      </div>
    </LocaleContext.Provider>
  );
}

export function useLocale() {
  const ctx = useContext(LocaleContext);
  if (!ctx) throw new Error("useLocale must be used inside LocaleProvider");
  return ctx;
}

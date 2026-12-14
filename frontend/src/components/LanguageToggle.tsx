"use client";

import { Locale } from "@/lib/i18n";

interface Props {
  locale: Locale;
  onChange: (next: Locale) => void;
}

export function LanguageToggle({ locale, onChange }: Props) {
  return (
    <div className="inline-flex rounded-full border border-slate-200 bg-slate-100 p-0.5 text-xs font-medium">
      <button
        type="button"
        onClick={() => onChange("fa")}
        className={`rounded-full px-3 py-1 transition ${
          locale === "fa" ? "bg-clinic-700 text-white shadow-sm" : "text-slate-600 hover:text-slate-900"
        }`}
      >
        فارسی
      </button>
      <button
        type="button"
        onClick={() => onChange("en")}
        className={`rounded-full px-3 py-1 transition ${
          locale === "en" ? "bg-clinic-700 text-white shadow-sm" : "text-slate-600 hover:text-slate-900"
        }`}
      >
        EN
      </button>
    </div>
  );
}

"use client";

import { useLocale } from "@/components/LocaleProvider";

export function LanguageToggle({ compact = false }: { compact?: boolean }) {
  const { locale, setLocale } = useLocale();

  if (compact) {
    return (
      <button
        type="button"
        onClick={() => setLocale(locale === "fa" ? "en" : "fa")}
        className="px-3 py-1.5 rounded-full bg-[#eef5f4] text-[#0b5c55] text-xs font-semibold hover:bg-[#d8f1ed] transition"
        aria-label="Toggle language"
      >
        {locale === "fa" ? "EN" : "فارسی"}
      </button>
    );
  }

  return (
    <div
      className="inline-flex items-center bg-[#eef5f4] rounded-full p-[3px] text-[13px]"
      role="group"
      aria-label="Language switcher"
    >
      <button
        type="button"
        onClick={() => setLocale("fa")}
        className={`rounded-full px-3 py-[3px] font-semibold transition ${
          locale === "fa"
            ? "bg-[#0f766e] text-white"
            : "text-[#4f625f] hover:text-[#10211f]"
        }`}
      >
        فارسی
      </button>
      <button
        type="button"
        onClick={() => setLocale("en")}
        className={`rounded-full px-3 py-[3px] font-semibold transition ${
          locale === "en"
            ? "bg-[#0f766e] text-white"
            : "text-[#4f625f] hover:text-[#10211f]"
        }`}
      >
        EN
      </button>
    </div>
  );
}

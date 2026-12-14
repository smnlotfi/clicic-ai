"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { apiFetch, UserResponse } from "@/lib/api";
import { useLocale } from "@/components/LocaleProvider";
import { LanguageToggle } from "@/components/LanguageToggle";
import { PlusBrandIcon } from "@/components/Icons";

export default function HomePage() {
  const { t } = useLocale();
  const router = useRouter();
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    apiFetch<UserResponse>("/auth/me")
      .then((me) => {
        router.replace(me.role === "admin" ? "/admin" : me.role === "doctor" ? "/doctor" : "/patient");
      })
      .catch(() => {
        setChecking(false);
      });
  }, [router]);

  return (
    <main className="min-h-screen flex flex-col bg-[#f3f8f7]">
      <header className="h-16 bg-white border-b border-[#dbe8e5] px-4 md:px-6 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="w-9 h-9 rounded-[10px] bg-[#0f766e] text-white grid place-items-center">
            <PlusBrandIcon />
          </span>
          <span className="font-bold text-[17px] text-[#10211f]">{t.brand}</span>
        </div>
        <LanguageToggle />
      </header>

      <div className="flex-1 flex items-center justify-center p-4">
        <div className="sc-card p-8 max-w-md w-full text-center space-y-5 shadow-sm">
          <div className="w-14 h-14 mx-auto rounded-2xl bg-[#d8f1ed] text-[#0f766e] grid place-items-center">
            <PlusBrandIcon size={28} />
          </div>
          <div className="space-y-1.5">
            <h1 className="text-2xl font-bold text-[#10211f]">{t.brand}</h1>
            <p className="text-sm text-[#4f625f] leading-relaxed">{t.subtitle}</p>
          </div>
          {checking ? (
            <p className="text-xs text-[#4f625f]">{t.loading}</p>
          ) : (
            <div className="flex flex-col sm:flex-row gap-3 pt-2">
              <Link href="/login" className="sc-btn flex-1 no-underline">
                {t.login}
              </Link>
              <Link href="/register" className="sc-btn-ghost flex-1 min-h-[44px] no-underline">
                {t.register}
              </Link>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}

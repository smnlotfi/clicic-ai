"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ApiError, apiFetch } from "@/lib/api";
import { useLocale } from "@/components/LocaleProvider";
import { LanguageToggle } from "@/components/LanguageToggle";
import { PlusBrandIcon } from "@/components/Icons";

export default function RegisterPage() {
  const { t } = useLocale();
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await apiFetch("/auth/register", {
        method: "POST",
        body: JSON.stringify({
          email,
          password,
          full_name: fullName,
          phone: phone || null,
        }),
      });
      router.push("/patient");
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setError(t.rateLimited);
      } else if (err instanceof Error) {
        setError(err.message);
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="min-h-screen flex flex-col bg-[#f3f8f7]">
      <header className="h-16 bg-white border-b border-[#dbe8e5] px-4 md:px-6 flex items-center justify-between">
        <Link href="/" className="flex items-center gap-2.5 no-underline text-[#10211f]">
          <span className="w-9 h-9 rounded-[10px] bg-[#0f766e] text-white grid place-items-center">
            <PlusBrandIcon />
          </span>
          <span className="font-bold text-[17px]">{t.brand}</span>
        </Link>
        <LanguageToggle />
      </header>

      <div className="flex-1 flex items-center justify-center p-4">
        <div className="sc-card p-6 sm:p-8 max-w-md w-full space-y-5 shadow-sm">
          <div className="space-y-1">
            <h1 className="text-xl font-bold text-[#10211f]">{t.register}</h1>
            <p className="text-xs text-[#4f625f]">{t.subtitle}</p>
          </div>

          <form onSubmit={onSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label className="block text-[13px] font-medium text-[#4f625f]" htmlFor="reg-name">
                {t.fullName}
              </label>
              <input
                id="reg-name"
                type="text"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="sc-input"
              />
            </div>

            <div className="space-y-1.5">
              <label className="block text-[13px] font-medium text-[#4f625f]" htmlFor="reg-email">
                {t.email}
              </label>
              <input
                id="reg-email"
                type="email"
                required
                dir="ltr"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="sc-input"
              />
            </div>

            <div className="space-y-1.5">
              <label className="block text-[13px] font-medium text-[#4f625f]" htmlFor="reg-phone">
                {t.phone}
              </label>
              <input
                id="reg-phone"
                type="tel"
                dir="ltr"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                className="sc-input"
              />
            </div>

            <div className="space-y-1.5">
              <label className="block text-[13px] font-medium text-[#4f625f]" htmlFor="reg-password">
                {t.password} ({t.passwordHint})
              </label>
              <input
                id="reg-password"
                type="password"
                required
                minLength={10}
                dir="ltr"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="sc-input"
              />
            </div>

            {error && (
              <div className="rounded-xl bg-[#fde9e6] border border-[#e9a79f] px-3.5 py-2.5 text-sm text-[#a3261b]">
                {error}
              </div>
            )}

            <button type="submit" disabled={loading} className="sc-btn w-full">
              {loading ? t.loading : t.submitRegister}
            </button>
          </form>

          <p className="text-xs text-center text-[#4f625f]">
            {t.haveAccount}{" "}
            <Link href="/login" className="text-[#0f766e] font-semibold hover:underline">
              {t.login}
            </Link>
          </p>
        </div>
      </div>
    </main>
  );
}

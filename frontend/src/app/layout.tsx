import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Smart Clinic AI",
  description: "Bilingual AI Clinic Management System",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fa" dir="rtl">
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased">{children}</body>
    </html>
  );
}

import type { Metadata } from "next";
import "./globals.css";
import { LocaleProvider } from "@/components/LocaleProvider";

export const metadata: Metadata = {
  title: "کلینیک هوشمند | Smart Clinic",
  description: "سامانه هوشمند نوبت‌دهی و دستیار کلینیک",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="fa" dir="rtl" suppressHydrationWarning>
      <body className="antialiased min-h-screen bg-[#f3f8f7] text-[#10211f]">
        <LocaleProvider>{children}</LocaleProvider>
      </body>
    </html>
  );
}

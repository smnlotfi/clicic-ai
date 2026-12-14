export type Locale = "fa" | "en";

export const dictionary = {
  fa: {
    appName: "کلینیک هوشمند",
    subtitle: "سامانه نوبت‌دهی و مدیریت کلینیک مبتنی بر هوش مصنوعی",
    phaseStatus: "فاز ۱ آماده است — زیرساخت و دیتابیس متصل شد",
    checkHealth: "بررسی وضعیت سرور",
    healthy: "سرویس آماده است",
    unhealthy: "خطا در اتصال به سرور",
  },
  en: {
    appName: "Smart Clinic",
    subtitle: "AI-Powered Clinic Management & Appointment System",
    phaseStatus: "Phase 1 Ready — Infrastructure & Database Connected",
    checkHealth: "Check Backend Health",
    healthy: "Service Ready",
    unhealthy: "Backend Unavailable",
  },
} as const;

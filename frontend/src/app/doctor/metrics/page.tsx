"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { apiFetch, UserResponse } from "@/lib/api";

export default function DoctorMetricsRedirectPage() {
  const router = useRouter();

  useEffect(() => {
    apiFetch<UserResponse>("/auth/me")
      .then((me) => {
        if (me.role === "admin") router.replace("/admin");
        else if (me.role === "doctor") router.replace("/doctor");
        else router.replace("/patient");
      })
      .catch(() => {
        router.replace("/login");
      });
  }, [router]);

  return null;
}

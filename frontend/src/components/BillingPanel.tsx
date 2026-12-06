"use client";

import React, { useEffect, useState } from "react";
import { Check, CreditCard, Loader2, Shield } from "lucide-react";
import { fetchPlans, upgradePlan } from "@/lib/api";
import type { BillingPlan, UserProfile } from "@/lib/types";

interface BillingPanelProps {
  user: UserProfile;
  onUserRefresh: () => Promise<void>;
}

export function BillingPanel({ user, onUserRefresh }: BillingPanelProps) {
  const [plans, setPlans] = useState<BillingPlan[]>([]);
  const [upgrading, setUpgrading] = useState<string | null>(null);
  const [invoiceMsg, setInvoiceMsg] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    fetchPlans()
      .then((res) => setPlans(res.plans))
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Failed to load plans.")
      );
  }, []);

  async function handleUpgrade(planId: "free" | "pro" | "enterprise") {
    setError("");
    setInvoiceMsg("");
    setUpgrading(planId);
    try {
      const res = await upgradePlan(planId);
      await onUserRefresh();
      setInvoiceMsg(
        `Plan updated to ${res.plan.toUpperCase()} (Invoice: ${res.invoice_id} · $${res.amount_usd}/mo).`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Plan update failed.");
    } finally {
      setUpgrading(null);
    }
  }

  return (
    <div className="flex-1 overflow-y-auto p-6 lg:p-10">
      <div className="max-w-5xl mx-auto space-y-6">
        <div>
          <h1 className="text-2xl font-semibold text-white">
            Workspace Plans & Quota Metering
          </h1>
          <p className="text-sm text-zinc-400 mt-1">
            Per-tenant rate limits and monthly query/document quotas enforced in
            FastAPI before execution.
          </p>
        </div>

        {invoiceMsg && (
          <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-sm text-emerald-300 flex items-center gap-2">
            <Check className="w-4 h-4 shrink-0" />
            {invoiceMsg}
          </div>
        )}
        {error && (
          <div className="p-4 rounded-xl bg-red-500/10 border border-red-500/30 text-sm text-red-300">
            {error}
          </div>
        )}

        <div className="grid md:grid-cols-3 gap-5">
          {plans.map((p) => {
            const isCurrent = user.tenant.plan === p.id;
            return (
              <div
                key={p.id}
                className={`rounded-2xl p-6 border flex flex-col justify-between ${
                  p.id === "pro"
                    ? "bg-gradient-to-b from-[#161B28] to-[#10141D] border-amber-500/40"
                    : "bg-[#10141D] border-white/10"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between">
                    <span className="text-base font-semibold text-white">
                      {p.name}
                    </span>
                    {isCurrent && (
                      <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/25 text-[11px] font-medium">
                        Current Plan
                      </span>
                    )}
                  </div>
                  <div className="mt-4 flex items-baseline gap-1">
                    <span className="text-3xl font-bold text-white">
                      ${p.price_usd}
                    </span>
                    <span className="text-xs text-zinc-500">/ month</span>
                  </div>
                  <div className="mt-2 text-xs text-zinc-400 font-mono">
                    {p.monthly_query_limit.toLocaleString()} queries ·{" "}
                    {p.monthly_doc_limit.toLocaleString()} docs
                  </div>

                  <ul className="mt-6 space-y-2.5 text-sm text-zinc-300">
                    {p.features.map((feat) => (
                      <li key={feat} className="flex items-start gap-2 text-xs">
                        <Check className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                        {feat}
                      </li>
                    ))}
                  </ul>
                </div>

                <button
                  type="button"
                  disabled={isCurrent || upgrading !== null}
                  onClick={() => handleUpgrade(p.id)}
                  className={`mt-7 w-full py-2.5 px-4 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition ${
                    isCurrent
                      ? "bg-white/5 text-zinc-500 cursor-default"
                      : p.id === "pro"
                        ? "bg-amber-500 hover:bg-amber-400 text-zinc-950 cursor-pointer"
                        : "bg-white/10 hover:bg-white/15 text-white cursor-pointer"
                  }`}
                >
                  {upgrading === p.id ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <CreditCard className="w-4 h-4" />
                  )}
                  {isCurrent ? "Active Workspace Plan" : `Switch to ${p.name}`}
                </button>
              </div>
            );
          })}
        </div>

        <div className="rounded-xl bg-[#10141D] border border-white/10 p-4 text-xs text-zinc-400 flex items-center gap-2.5">
          <Shield className="w-4 h-4 text-amber-400 shrink-0" />
          <span>
            Plan switches immediately update tenant limits and persist a{" "}
            <code className="text-zinc-200">BillingEvent</code> record in the
            database. Connect Stripe or Razorpay webhooks in{" "}
            <code className="text-zinc-200">backend/main.py</code> when going live
            with real payments.
          </span>
        </div>
      </div>
    </div>
  );
}

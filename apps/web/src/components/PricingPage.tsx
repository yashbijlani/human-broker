import React, { useEffect, useState } from "react";
import { initializePaddle, type Paddle } from "@paddle/paddle-js";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";

export interface Tier {
  name: "Starter" | "Pro" | "Advanced";
  description: string;
  features: string[];
  priceId: { month: string; year: string };
  badge?: string;
}

// Sandbox price IDs (Paddle catalog created via MCP, 2026-12-17; Starter
// repriced to $5/mo, $40/yr on 2026-12-20). To go live, replace with live
// price IDs (or override via env-driven config later).
export const TIERS: Tier[] = [
  {
    name: "Starter",
    description: "For getting matched.",
    features: [
      "Smarter matching & evaluations",
      "40 searches a day",
      "20 introductions a day",
      "4M tokens a month",
    ],
    priceId: {
      month: "pri_01ma9pqkdavys587fm63fqhfaj",
      year: "pri_01ma9pqksf95d2x5xgfd8127hx",
    },
  },
  {
    name: "Pro",
    description: "For active job seekers and hirers.",
    badge: "Most popular",
    features: [
      "Everything in Starter",
      "Priority matching queue",
      "60 searches a day",
      "30 introductions a day",
      "9M tokens a month",
    ],
    priceId: {
      month: "pri_01m9zxpefsgz0pr8g29jh9hxk9",
      year: "pri_01m9zxperrbehsg4f4qfebyzg6",
    },
  },
  {
    name: "Advanced",
    description: "For power users who search daily.",
    features: [
      "Everything in Pro",
      "Deepest evaluations",
      "100 searches a day",
      "50 introductions a day",
      "Priority support",
    ],
    priceId: {
      month: "pri_01m9zxpfbp8k9y0msrj985mhgv",
      year: "pri_01m9zxpfrtkv698dy2jtw3bpk7",
    },
  },
];

const FREE_FEATURES = [
  "25 searches a day",
  "5 introductions a day",
  "3M tokens a month",
  "Free forever",
];

type Cycle = "month" | "year";

function paddleConfig(): { token: string; environment: "sandbox" | "production" } {
  const token = import.meta.env.VITE_PADDLE_CLIENT_TOKEN as string | undefined;
  const environment = import.meta.env.VITE_PADDLE_ENVIRONMENT as string | undefined;
  if (!token || !environment) {
    // Fail loudly: never silently default the environment or fake a token.
    throw new Error(
      "Paddle is not configured: set VITE_PADDLE_CLIENT_TOKEN and " +
        "VITE_PADDLE_ENVIRONMENT (sandbox|production) in the web app environment.",
    );
  }
  if (environment !== "sandbox" && environment !== "production") {
    throw new Error(
      `Invalid VITE_PADDLE_ENVIRONMENT '${environment}': expected 'sandbox' or 'production'.`,
    );
  }
  return { token, environment };
}

export function PricingPage() {
  const [cycle, setCycle] = useState<Cycle>("month");
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [userId, setUserId] = useState<string | null>(null);
  const [paddle, setPaddle] = useState<Paddle | null>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const { token, environment } = paddleConfig();
        const paddle = await initializePaddle({ token, environment });
        if (!alive || !paddle) return;
        setPaddle(paddle);
        // Prefill signed-in user (best-effort; works only with a stored token).
        try {
          const me = await api.me();
          if (alive) {
            setUserEmail(me.user.email);
            setUserId(me.user.id);
          }
        } catch {
          /* signed-out visitor: checkout collects the email itself */
        }
      } catch (err) {
        if (alive) {
          setError(err instanceof Error ? err.message : "Paddle failed to load.");
        }
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!paddle) return;
    let alive = true;
    (async () => {
      try {
        const preview = await paddle.PricePreview({
          items: TIERS.map((tier) => ({ priceId: tier.priceId[cycle], quantity: 1 })),
        });
        if (!alive) return;
        const byPriceId = new Map<string, string>();
        for (const item of preview.data.details.lineItems) {
          byPriceId.set(item.price.id, item.formattedTotals.total);
        }
        const next: Record<string, string> = {};
        for (const tier of TIERS) {
          const formatted = byPriceId.get(tier.priceId[cycle]);
          if (formatted) next[tier.name] = formatted;
        }
        setPrices(next);
      } catch (err) {
        if (alive) {
          setError(err instanceof Error ? err.message : "Couldn't load prices.");
        }
      }
    })();
    return () => {
      alive = false;
    };
  }, [cycle, paddle]);

  const subscribe = (tier: Tier) => {
    if (!paddle) {
      setError("Checkout isn't ready yet — try again in a moment.");
      return;
    }
    paddle.Checkout.open({
      items: [{ priceId: tier.priceId[cycle], quantity: 1 }],
      ...(userEmail ? { customer: { email: userEmail } } : {}),
      ...(userId ? { customData: { user_id: userId } } : {}),
      settings: {
        displayMode: "overlay",
        variant: "one-page",
        successUrl: "https://nameone.ai/welcome",
      },
    });
  };

  return (
    <div className="min-h-screen bg-stone-50 px-4 py-10 text-stone-900">
      <div className="mx-auto w-full max-w-6xl space-y-10">
        <header className="flex items-center justify-between">
          <a href="/" className="font-serif text-lg font-semibold tracking-tight">
            NameOne
          </a>
          <nav className="flex items-center gap-5 text-xs text-stone-500">
            <a href="/about" className="underline-offset-4 hover:underline">
              About
            </a>
            <a href="/pricing" className="font-medium text-stone-900 underline-offset-4 hover:underline">
              Pricing
            </a>
            <a href="/" className="underline-offset-4 hover:underline">
              Open app
            </a>
          </nav>
        </header>

        <div className="space-y-3 text-center">
          <h1 className="font-serif text-4xl tracking-tight">Pricing</h1>
          <p className="mx-auto max-w-xl text-sm text-stone-600">
            Free for people being discovered. Paid tiers upgrade your own searching
            and matching — smarter evaluations, more searches, more introductions.
          </p>
          <div className="flex items-center justify-center gap-2 pt-2">
            {(["month", "year"] as Cycle[]).map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={cycle === c}
                onClick={() => {
                  setCycle(c);
                  setPrices({});
                }}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                  cycle === c
                    ? "border-stone-900 bg-stone-900 text-stone-50"
                    : "border-stone-300 bg-stone-100 text-stone-700 hover:border-stone-500"
                }`}
              >
                {c === "month" ? "Monthly" : "Yearly"}
                {c === "year" && (
                  <span
                    className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold leading-none ${
                      cycle === c ? "bg-stone-50 text-stone-900" : "bg-stone-900 text-stone-50"
                    }`}
                  >
                    save 33%
                  </span>
                )}
              </button>
            ))}
          </div>
        </div>

        {error && (
          <p className="rounded-md border border-rose-300 bg-rose-50 p-3 text-center text-sm text-rose-800">
            {error}
          </p>
        )}

        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
          {/* Free card */}
          <div className="flex flex-col rounded-2xl border border-stone-300 bg-stone-100 p-5">
            <h2 className="font-serif text-xl">Free</h2>
            <p className="mt-1 text-xs text-stone-500">For meeting people.</p>
            <p className="mt-4 text-2xl font-semibold">
              $0
              <span className="ml-1 text-xs font-normal text-stone-500">forever</span>
            </p>
            <ul className="mt-4 flex-1 space-y-1.5 text-xs text-stone-600">
              {FREE_FEATURES.map((feature) => (
                <li key={feature}>— {feature}</li>
              ))}
            </ul>
            <a
              href="/"
              className="mt-5 inline-flex items-center justify-center rounded-full border border-stone-400 bg-stone-100 px-4 py-2 text-sm font-medium transition-colors hover:border-stone-900"
            >
              Get started
            </a>
          </div>

          {TIERS.map((tier) => (
            <div
              key={tier.name}
              className={`relative flex flex-col rounded-2xl border bg-stone-100 p-5 ${
                tier.badge
                  ? "border-stone-900 shadow-lg ring-1 ring-stone-900"
                  : "border-stone-300"
              }`}
            >
              {tier.badge && (
                <span className="absolute -top-2.5 right-4 rounded-full bg-stone-900 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-stone-50">
                  {tier.badge}
                </span>
              )}
              <h2 className="font-serif text-xl">{tier.name}</h2>
              <p className="mt-1 text-xs text-stone-500">{tier.description}</p>
              <p className="mt-4 flex items-baseline gap-1 text-2xl font-semibold">
                {prices[tier.name] ? (
                  <>{prices[tier.name]}</>
                ) : (
                  <span
                    aria-label="Loading price"
                    className="inline-block h-7 w-20 animate-pulse rounded bg-stone-300 align-middle"
                  />
                )}
                <span className="text-xs font-normal text-stone-500">
                  / {cycle === "month" ? "month" : "year"}
                </span>
              </p>
              <ul className="mt-4 flex-1 space-y-1.5 text-xs text-stone-600">
                {tier.features.map((feature) => (
                  <li key={feature}>— {feature}</li>
                ))}
              </ul>
              <Button
                type="button"
                className="mt-5 bg-stone-900 text-stone-50 hover:bg-stone-700"
                onClick={() => subscribe(tier)}
              >
                Subscribe
              </Button>
            </div>
          ))}
        </div>

        <div className="space-y-2 text-center">
          <p className="text-[11px] text-stone-500">
            Prices shown in your local currency, taxes included where Paddle calculates
            them. Cancel anytime from your account.
          </p>
          <nav className="flex items-center justify-center gap-5 text-xs text-stone-500">
            <a href="/about" className="underline-offset-4 hover:underline">
              About
            </a>
            <a href="/terms" className="underline-offset-4 hover:underline">
              Terms
            </a>
            <a href="/privacy" className="underline-offset-4 hover:underline">
              Privacy
            </a>
            <a href="/" className="font-medium text-stone-900 underline underline-offset-4">
              Back to NameOne
            </a>
          </nav>
        </div>
      </div>
    </div>
  );
}

export function WelcomePage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-stone-50 px-4 text-stone-900">
      <div className="w-full max-w-md space-y-4 text-center">
        <h1 className="font-serif text-3xl tracking-tight">You're in.</h1>
        <p className="text-sm leading-relaxed text-stone-600">
          Your subscription is being set up — your agent will pick up your new plan
          in a moment. Head back to your agent to start searching.
        </p>
        <a
          href="/"
          className="inline-block rounded-full bg-stone-900 px-5 py-2 text-sm font-medium text-stone-50 transition-colors hover:bg-stone-700"
        >
          Open NameOne
        </a>
      </div>
    </div>
  );
}

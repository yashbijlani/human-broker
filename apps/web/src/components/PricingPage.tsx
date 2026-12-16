import React, { useEffect, useState } from "react";
import { initializePaddle, type Paddle } from "@paddle/paddle-js";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";

export interface Tier {
  name: "Starter" | "Pro" | "Advanced";
  description: string;
  features: string[];
  priceId: { month: string; year: string };
}

// Sandbox price IDs (Paddle catalog created via MCP, 2026-12-17). To go live,
// replace with live price IDs (or override via env-driven config later).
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
      month: "pri_01m9zxpcvwcs0svvkqcs7pd9ry",
      year: "pri_01m9zxpd56zkgajhdzfd1r4tae",
    },
  },
  {
    name: "Pro",
    description: "For active job seekers and hirers.",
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
    <div className="min-h-screen bg-stone-50 px-4 py-12 dark:bg-stone-950">
      <div className="mx-auto w-full max-w-5xl space-y-8">
        <div className="space-y-2 text-center">
          <h1 className="font-serif text-4xl tracking-tight text-stone-900 dark:text-stone-100">
            Pricing
          </h1>
          <p className="text-sm text-stone-600 dark:text-stone-400">
            Free for people being discovered. Paid tiers upgrade your own searching
            and matching.
          </p>
          <div className="flex items-center justify-center gap-2 pt-2">
            {(["month", "year"] as Cycle[]).map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={cycle === c}
                onClick={() => setCycle(c)}
                className={`rounded-full border px-3 py-1.5 text-xs font-medium ${
                  cycle === c
                    ? "border-stone-900 bg-stone-900 text-stone-50 dark:border-stone-100 dark:bg-stone-100 dark:text-stone-900"
                    : "border-stone-300 bg-white text-stone-700 hover:border-stone-500"
                }`}
              >
                {c === "month" ? "Monthly" : "Yearly"}
              </button>
            ))}
          </div>
        </div>

        {error && (
          <p className="rounded-md border border-rose-300 bg-rose-50 p-3 text-center text-sm text-rose-800">
            {error}
          </p>
        )}

        <div className="grid gap-4 md:grid-cols-3">
          {TIERS.map((tier) => (
            <div
              key={tier.name}
              className="flex flex-col rounded-2xl border border-stone-300 bg-white p-5 dark:border-stone-700 dark:bg-stone-900"
            >
              <h2 className="font-serif text-xl text-stone-900 dark:text-stone-100">
                {tier.name}
              </h2>
              <p className="mt-1 text-xs text-stone-500">{tier.description}</p>
              <p className="mt-4 text-2xl font-semibold text-stone-900 dark:text-stone-100">
                {prices[tier.name] ?? "…"}
                <span className="ml-1 text-xs font-normal text-stone-500">
                  / {cycle === "month" ? "month" : "year"}
                </span>
              </p>
              <ul className="mt-4 flex-1 space-y-1.5 text-xs text-stone-600 dark:text-stone-300">
                {tier.features.map((feature) => (
                  <li key={feature}>— {feature}</li>
                ))}
              </ul>
              <Button
                type="button"
                className="mt-5 bg-stone-900 text-stone-50 dark:bg-stone-100 dark:text-stone-900"
                onClick={() => subscribe(tier)}
              >
                Subscribe
              </Button>
            </div>
          ))}
        </div>

        <p className="text-center text-[11px] text-stone-400">
          Prices shown in your local currency, taxes included where Paddle calculates
          them. Cancel anytime from your account.
        </p>
        <p className="text-center">
          <a href="/" className="text-xs underline underline-offset-4 hover:text-stone-900">
            Back to NameOne
          </a>
        </p>
      </div>
    </div>
  );
}

export function WelcomePage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-stone-50 px-4 dark:bg-stone-950">
      <div className="w-full max-w-md space-y-4 text-center">
        <h1 className="font-serif text-3xl tracking-tight text-stone-900 dark:text-stone-100">
          You're in.
        </h1>
        <p className="text-sm leading-relaxed text-stone-600 dark:text-stone-400">
          Your subscription is being set up — your agent will pick up your new plan
          in a moment. Head back to your agent to start searching.
        </p>
        <a
          href="/"
          className="inline-block rounded-full bg-stone-900 px-5 py-2 text-sm font-medium text-stone-50 dark:bg-stone-100 dark:text-stone-900"
        >
          Open NameOne
        </a>
      </div>
    </div>
  );
}

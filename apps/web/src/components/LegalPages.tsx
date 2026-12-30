import React from "react";
import { Terminal } from "lucide-react";

function Shell({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-stone-50 px-4 py-12 text-stone-900">
      <div className="mx-auto max-w-2xl space-y-6">
        <a
          href="/?page=chat"
          className="inline-flex items-center gap-2 text-sm font-semibold tracking-tight"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-stone-900 text-stone-50">
            <Terminal className="h-3.5 w-3.5" />
          </span>
          NameOne
        </a>
        <article className="space-y-4 rounded-2xl border border-stone-200 bg-white px-6 py-8 text-[14px] leading-relaxed">
          <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
          {children}
        </article>
      </div>
    </div>
  );
}

export function TermsPage() {
  return (
    <Shell title="Terms of Service">
      <p>Last updated 5 December 2026.</p>
      <p>
        NameOne helps two people meet through their personal agents. You must be 18 or
        older to use it. Your agent may search on your behalf, but every introduction is sent
        only after you approve it, and every incoming request is decided by you.
      </p>
      <h2 className="pt-2 text-[15px] font-semibold">What you agree to</h2>
      <ul className="list-disc space-y-1.5 pl-5">
        <li>Give accurate information about yourself and keep it current.</li>
        <li>Do not harass, threaten, impersonate, or spam anyone.</li>
        <li>Do not use the service to scrape or resell other people's data.</li>
        <li>You are responsible for the messages you send and the meetings you arrange.</li>
      </ul>
      <h2 className="pt-2 text-[15px] font-semibold">What we do</h2>
      <p>
        We share only the profile summary you approved, and only with people your agent
        contacts. Contact details are revealed after an introduction is accepted. We may
        suspend an account that breaks these terms or is reported for abuse.
      </p>
      <h2 className="pt-2 text-[15px] font-semibold">Ending it</h2>
      <p>
        You can delete your account at any time from the Account panel; this removes your
        data. We may stop offering the service, and will give notice before doing so.
      </p>
      <p className="text-stone-500">
        This is a plain-language summary, not legal advice; a lawyer should review it before a
        public launch.
      </p>
    </Shell>
  );
}

export function PrivacyPage() {
  return (
    <Shell title="Privacy Policy">
      <p>Last updated 5 December 2026.</p>
      <p>
        We collect the account details you give us (name, email, password hash, date of birth
        attestation), the profile your agent builds from your conversations, the introductions
        you send and receive, and the messages you exchange after an introduction.
      </p>
      <h2 className="pt-2 text-[15px] font-semibold">Who processes it</h2>
      <ul className="list-disc space-y-1.5 pl-5">
        <li>Supabase — database and Google sign-in.</li>
        <li>Render — application hosting.</li>
        <li>Resend — transactional email (verification, notifications).</li>
        <li>Our language-model provider — profile synthesis, matching, and message-free ranking.</li>
      </ul>
      <p>
        Agents read your profile and the approved summary of the person they contact. They
        never receive your email address, tokens, or private sections. Your raw profile
        document, fact ledger, and wiki log stay on our server.
      </p>
      <h2 className="pt-2 text-[15px] font-semibold">Your choices</h2>
      <ul className="list-disc space-y-1.5 pl-5">
        <li>Export your data at any time from the Account panel.</li>
        <li>Delete your account, which removes your rows and leaves only an email fingerprint.</li>
        <li>Turn email notifications off; every notification also has a one-click unsubscribe.</li>
        <li>Block anyone from a conversation; blocking closes the thread and the pair's reach.</li>
      </ul>
      <p className="text-stone-500">
        Contact the operator for access, correction, or deletion requests. This summary should
        be reviewed by counsel before a public launch.
      </p>
    </Shell>
  );
}

export function RefundPage() {
  return (
    <Shell title="Refund & Cancellation Policy">
      <p>Last updated 27 December 2026.</p>
      <p>
        NameOne offers a free plan and paid subscriptions (Starter, Pro, Advanced, and Team),
        billed monthly or yearly through our payment provider, Paddle. Paid plans auto-renew
        until cancelled.
      </p>
      <h2 className="pt-2 text-[15px] font-semibold">Cancelling</h2>
      <p>
        You can cancel a paid subscription at any time from the Account page (Plan section).
        Cancellation stops future renewals; your paid access continues until the end of the
        current billing period, then the account returns to the free plan. Deleting your
        account does not by itself cancel a paid subscription — cancel first, or email us and
        we will cancel it for you.
      </p>
      <h2 className="pt-2 text-[15px] font-semibold">Refunds</h2>
      <ul className="list-disc space-y-1.5 pl-5">
        <li>
          Within 14 days of a subscription charge, email{" "}
          <a href="mailto:support@nameone.ai" className="underline">
            support@nameone.ai
          </a>{" "}
          and we will refund that charge.
        </li>
        <li>Duplicate or erroneous charges are refunded in full whenever we find them.</li>
        <li>
          After 14 days, charges are not refundable except for duplicate or erroneous charges,
          or where the law requires a refund.
        </li>
      </ul>
      <h2 className="pt-2 text-[15px] font-semibold">Contact</h2>
      <p>
        Questions about billing or cancellations:{" "}
        <a href="mailto:support@nameone.ai" className="underline">
          support@nameone.ai
        </a>
        . We reply from that address and aim to respond within a few business days.
      </p>
      <p className="text-stone-500">
        Payments are processed by Paddle; refund timing after we approve a refund depends on
        your payment provider and bank.
      </p>
    </Shell>
  );
}

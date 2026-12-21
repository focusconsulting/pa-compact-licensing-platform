"use client";

import {
  ProcessList,
  ProcessListHeading,
  ProcessListItem,
} from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import PrivilegePage from "src/app/privileges/PrivilegePage";
import AlertBanner from "src/components/AlertBanner";
import ProtectedRoute from "src/components/ProtectedRoute";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { loadStates, nameOfState } from "src/lib/application";
import { formatDate } from "src/lib/dates";
import {
  Payment,
  formatCents,
  listStateNames,
  loadAwaitingPayment,
  loadPayments,
} from "src/lib/privileges";

// The payment provider tells the API about a payment a moment after it sends the PA back
// here, so the page asks a few times before saying the payment is still being confirmed.
const PAYMENT_CHECKS = 5;
const PAYMENT_CHECK_DELAY_MS = 2000;

const wait = (milliseconds: number) =>
  new Promise((resolve) => {
    setTimeout(resolve, milliseconds);
  });

/** Resolves true once the PA has no request awaiting payment, or false after the last check. */
function confirmPayment(check = 1): Promise<boolean> {
  return loadAwaitingPayment().then((awaiting) => {
    if (awaiting.requests.length === 0) return true;
    if (check >= PAYMENT_CHECKS) return false;
    return wait(PAYMENT_CHECK_DELAY_MS).then(() => confirmPayment(check + 1));
  });
}

/** What the page shows once the payment is confirmed: the newest payment, and the names of the states it paid. */
interface ConfirmedPayment {
  payment: Payment;
  stateNames: string[];
}

interface PaymentReceiptProps {
  confirmed: ConfirmedPayment;
}

function PaymentReceipt({ confirmed }: PaymentReceiptProps) {
  const { t } = useTranslation("privileges");
  const { user } = useCurrentUser();
  const { payment, stateNames } = confirmed;
  const states = listStateNames(stateNames);
  const steps = ["next1", "next2", "next3", "next4"] as const;
  return (
    <>
      <AlertBanner type="success" heading={t("paid.heading")} headingLevel="h1">
        <p className="margin-top-0">
          {t("paid.applied", {
            states,
            total: formatCents(payment.amount_cents),
            date: formatDate(payment.paid_at),
          })}
        </p>
        <ul className="usa-list margin-bottom-0">
          {payment.fees.map((fee) => (
            <li key={fee.description}>
              {t("paid.fee", {
                description: fee.description,
                amount: formatCents(fee.amount_cents),
              })}
            </li>
          ))}
        </ul>
      </AlertBanner>
      {user && <p>{t("paid.receipt", { email: user.email })}</p>}
      <h2>{t("paid.nextHeading")}</h2>
      <ProcessList>
        {steps.map((step) => (
          <ProcessListItem key={step}>
            <ProcessListHeading type="p" className="font-sans-md text-normal">
              {t(`paid.${step}`, { states, count: stateNames.length })}
            </ProcessListHeading>
          </ProcessListItem>
        ))}
      </ProcessList>
    </>
  );
}

/** Waits for the API to confirm the payment, then shows what the PA paid. */
function PaidPage() {
  const { t } = useTranslation("privileges");
  const router = useRouter();
  const [confirmed, setConfirmed] = useState<ConfirmedPayment | null>(null);
  const [isStillConfirming, setIsStillConfirming] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    confirmPayment()
      .then(async (isConfirmed) => {
        if (!isConfirmed) {
          if (isLatestRequest) setIsStillConfirming(true);
          return;
        }
        const [payments, allStates] = await Promise.all([
          loadPayments(),
          loadStates(),
        ]);
        const [newest] = payments;
        // A PA who opens this page without having paid has no payment to show.
        if (!newest) {
          router.replace("/dashboard");
          return;
        }
        // Each state has two fees; the Set keeps one name per state.
        const stateNames = [
          ...new Set(newest.fees.map((fee) => fee.remote_state_code)),
        ].map((code) => nameOfState(allStates, code));
        if (isLatestRequest) setConfirmed({ payment: newest, stateNames });
      })
      .catch(() => {
        if (isLatestRequest) setFailed(true);
      });
    return () => {
      isLatestRequest = false;
    };
  }, [router]);

  return (
    <PrivilegePage failed={failed}>
      {confirmed && <PaymentReceipt confirmed={confirmed} />}
      {isStillConfirming && (
        <AlertBanner type="info" slim>
          {t("paid.confirming")}
        </AlertBanner>
      )}
      {(confirmed || isStillConfirming) && (
        <p className="margin-top-4">
          <Link href="/dashboard" className="usa-link">
            {t("paid.dashboard")}
          </Link>
        </p>
      )}
    </PrivilegePage>
  );
}

/** The page the payment provider sends the PA back to after they pay. */
export default function Page() {
  return (
    <ProtectedRoute>
      <PaidPage />
    </ProtectedRoute>
  );
}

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
// here, so the page asks the API up to five times, two seconds apart, before saying the payment
// is still being confirmed.
const MAX_PAYMENT_CHECKS = 5;
const PAYMENT_CHECK_DELAY_MS = 2000;

/** Returns a promise that resolves after `milliseconds`. */
const waitMilliseconds = (milliseconds: number) =>
  new Promise((resolve) => {
    setTimeout(resolve, milliseconds);
  });

/** Asks the API whether the PA still has a request awaiting payment, up to `MAX_PAYMENT_CHECKS` times. Resolves true once there is none, or false after the last check. `checkNumber` counts the checks, from 1. */
function waitForPaymentConfirmation(checkNumber = 1): Promise<boolean> {
  return loadAwaitingPayment().then((awaitingPayment) => {
    if (awaitingPayment.requests.length === 0) return true;
    if (checkNumber >= MAX_PAYMENT_CHECKS) return false;
    return waitMilliseconds(PAYMENT_CHECK_DELAY_MS).then(() =>
      waitForPaymentConfirmation(checkNumber + 1),
    );
  });
}

/** What the page shows once the payment is confirmed: the newest payment, and the names of the states it paid. */
interface ConfirmedPayment {
  payment: Payment;
  stateNames: string[];
}

interface PaymentReceiptProps {
  confirmedPayment: ConfirmedPayment;
}

/** What the PA paid: the states, the total and each fee, then what happens next. */
function PaymentReceipt({ confirmedPayment }: PaymentReceiptProps) {
  const { t } = useTranslation("privileges");
  const { user } = useCurrentUser();
  const { payment, stateNames } = confirmedPayment;
  const stateNamesAsList = listStateNames(stateNames);
  const nextStepMessageKeys = ["next1", "next2", "next3", "next4"] as const;
  return (
    <>
      <AlertBanner type="success" heading={t("paid.heading")} headingLevel="h1">
        <p className="margin-top-0">
          {t("paid.applied", {
            states: stateNamesAsList,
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
        {nextStepMessageKeys.map((step) => (
          <ProcessListItem key={step}>
            <ProcessListHeading type="p" className="font-sans-md text-normal">
              {t(`paid.${step}`, {
                states: stateNamesAsList,
                count: stateNames.length,
              })}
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
  const [confirmedPayment, setConfirmedPayment] =
    useState<ConfirmedPayment | null>(null);
  const [isStillConfirming, setIsStillConfirming] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    waitForPaymentConfirmation()
      .then(async (isConfirmed) => {
        if (!isConfirmed) {
          if (isLatestRequest) setIsStillConfirming(true);
          return;
        }
        const [payments, allStates] = await Promise.all([
          loadPayments(),
          loadStates(),
        ]);
        const [newestPayment] = payments;
        // A PA who opens this page without having paid has no payment to show.
        if (!newestPayment) {
          router.replace("/dashboard");
          return;
        }
        // Each state has two fees; the Set keeps one name per state.
        const stateNames = [
          ...new Set(newestPayment.fees.map((fee) => fee.remote_state_code)),
        ].map((code) => nameOfState(allStates, code));
        if (isLatestRequest)
          setConfirmedPayment({ payment: newestPayment, stateNames });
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
      {confirmedPayment && (
        <PaymentReceipt confirmedPayment={confirmedPayment} />
      )}
      {isStillConfirming && (
        <AlertBanner type="info" slim>
          {t("paid.confirming")}
        </AlertBanner>
      )}
      {(confirmedPayment || isStillConfirming) && (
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

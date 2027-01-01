"use client";

import { Button, Checkbox, Form } from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import PrivilegePage from "src/app/privileges/PrivilegePage";
import AlertBanner from "src/components/AlertBanner";
import DataTable from "src/components/DataTable";
import ErrorSummary from "src/components/ErrorSummary";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { State, loadStates, nameOfState } from "src/lib/application";
import { ApiError } from "src/lib/apiError";
import { formatDate } from "src/lib/dates";
import {
  PrivilegeOptions,
  RequestToPay,
  formatCents,
  listStateNames,
  loadAwaitingPayment,
  loadPrivilegeOptions,
  startCheckout,
} from "src/lib/privileges";

/** The key of each message, under `errors` in the privileges translation file, that the form can show when starting the payment fails. */
type CheckoutErrorKey = "alreadyPaid" | "paymentUnavailable" | "pay";

/** The key of the message for each error code the API gives when it refuses to start a checkout. Any other failure shows the `pay` message. */
const MESSAGE_KEY_FOR_API_ERROR_CODE: Record<string, CheckoutErrorKey> = {
  CHECKOUT_ALREADY_PAID: "alreadyPaid",
  INVALID_TRANSITION: "alreadyPaid",
  PAYMENT_PROVIDER_UNAVAILABLE: "paymentUnavailable",
};

/** One line of the table: a fee, or the total. */
interface PaymentLine {
  key: string;
  item: string;
  expires: string;
  amountCents: number;
}

interface CheckoutFormProps {
  requests: RequestToPay[];
  totalCents: number;
  options: PrivilegeOptions;
  states: State[];
}

/** Step 3: the fees for each request awaiting payment and their total, and two statements the PA must tick before going to the payment provider's page. */
function CheckoutForm({
  requests,
  totalCents,
  options,
  states,
}: CheckoutFormProps) {
  const { t } = useTranslation("privileges");
  const [expiryAccepted, setExpiryAccepted] = useState(false);
  const [nonRefundableAccepted, setNonRefundableAccepted] = useState(false);
  const [problems, setProblems] = useState<{ id: string; message: string }[]>(
    [],
  );
  const [errorKey, setErrorKey] = useState<CheckoutErrorKey | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  /** Returns the name of the state with this two-letter code. */
  const stateNameForCode = (code: string) => nameOfState(states, code);
  // Requests record the license expiry from the day the PA applied, as the table shows.
  // If no request recorded one, use the license's current expiry.
  const expiresOn =
    requests.find((request) => request.expires_on)?.expires_on ??
    options.qualifying_license_expires_on;

  // The state's privilege fee is paid to the state; the administrative fee is paid to the compact.
  const paymentLines: PaymentLine[] = requests.flatMap((request) =>
    request.fees.map((fee) => ({
      key: `${request.id}-${fee.paid_to_state_code ?? "compact"}`,
      item: fee.paid_to_state_code
        ? t("pay.privilege", {
            state: stateNameForCode(request.remote_state_code),
          })
        : t("pay.administrativeFee"),
      expires:
        fee.paid_to_state_code && request.expires_on
          ? formatDate(request.expires_on)
          : "",
      amountCents: fee.amount_cents,
    })),
  );
  paymentLines.push({
    key: "total",
    item: t("pay.total"),
    expires: "",
    amountCents: totalCents,
  });

  /** Starts a checkout for the requests and sends the browser to the payment provider's page. Shows why when the API refuses. */
  async function startCheckoutAndGoToPayment() {
    setErrorKey(null);
    setIsSubmitting(true);
    try {
      const checkout = await startCheckout(requests.map(({ id }) => id));
      window.location.assign(checkout.checkout_url);
    } catch (error) {
      const code = error instanceof ApiError ? error.code : "";
      setErrorKey(MESSAGE_KEY_FOR_API_ERROR_CODE[code] ?? "pay");
      setIsSubmitting(false);
    }
  }

  /** Shows which statements the PA must still tick, or starts the payment when both are ticked. */
  const validateThenPay = (event: FormEvent) => {
    event.preventDefault();
    const problemsFound = [
      ...(expiryAccepted ? [] : [{ id: "expiry", message: t("fix.expiry") }]),
      ...(nonRefundableAccepted
        ? []
        : [{ id: "nonRefundable", message: t("fix.nonRefundable") }]),
    ];
    setProblems(problemsFound);
    if (problemsFound.length === 0) void startCheckoutAndGoToPayment();
  };

  /** Returns the message for the problem found with the input whose ID is `id`, or undefined when it has none. */
  const messageForInput = (id: string) =>
    problems.find((problem) => problem.id === id)?.message;
  /** Returns a checkbox the PA must tick, with its message above it when it was left unticked. */
  const renderAcknowledgementCheckbox = (
    id: string,
    label: string,
    checked: boolean,
    setChecked: (checked: boolean) => void,
  ) => (
    <div
      className={
        messageForInput(id) ? "usa-form-group usa-form-group--error" : undefined
      }
    >
      {messageForInput(id) && (
        <span className="usa-error-message">{messageForInput(id)}</span>
      )}
      <Checkbox
        id={id}
        name={id}
        label={`${label} *`}
        checked={checked}
        onChange={(event) => setChecked(event.target.checked)}
      />
    </div>
  );

  return (
    <Form onSubmit={validateThenPay} large noValidate className="maxw-none">
      <PageHeading title={t("pay.title")} />
      {problems.length > 0 && (
        <ErrorSummary heading={t("fix.pay")} items={problems} />
      )}
      {errorKey && (
        <AlertBanner type="error" heading={t("errors.heading")}>
          {t(`errors.${errorKey}`)}
        </AlertBanner>
      )}
      <p className="text-base">{t("required")}</p>
      <h2>{t("pay.heading")}</h2>
      <DataTable
        caption={t("pay.item")}
        rows={paymentLines}
        rowKey={(line) => line.key}
        columns={[
          { key: "item", header: t("pay.item"), cell: (line) => line.item },
          {
            key: "expires",
            header: t("pay.expires"),
            cell: (line) => line.expires,
          },
          {
            key: "fee",
            header: t("pay.fee"),
            cell: (line) => formatCents(line.amountCents),
          },
        ]}
      />
      {renderAcknowledgementCheckbox(
        "expiry",
        t("pay.expiry", {
          states: listStateNames(
            requests.map((request) =>
              stateNameForCode(request.remote_state_code),
            ),
          ),
          date: formatDate(expiresOn),
          licenseState: stateNameForCode(options.qualifying_license_state_code),
        }),
        expiryAccepted,
        setExpiryAccepted,
      )}
      {renderAcknowledgementCheckbox(
        "nonRefundable",
        t("pay.nonRefundable"),
        nonRefundableAccepted,
        setNonRefundableAccepted,
      )}
      <div className="margin-top-4 display-flex flex-align-center">
        <Button type="submit" className="margin-top-0" disabled={isSubmitting}>
          {t("pay.submit")}
        </Button>
        {/* The requests exist once the PA reaches this step, so Back leaves them on the dashboard to pay later. */}
        <Link href="/dashboard" className="usa-link margin-left-3">
          {t("back")}
        </Link>
      </div>
    </Form>
  );
}

/** What step 3 needs before it can show its form. */
interface CheckoutPageData {
  requests: RequestToPay[];
  totalCents: number;
  options: PrivilegeOptions;
  states: State[];
}

/** Loads the PA's requests awaiting payment, then shows step 3. A PA with nothing to pay, or who can no longer apply, is sent to the dashboard. */
function CheckoutPage() {
  const router = useRouter();
  const [loaded, setLoaded] = useState<CheckoutPageData | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    Promise.all([loadAwaitingPayment(), loadPrivilegeOptions(), loadStates()])
      .then(([awaitingPayment, options, states]) => {
        // `nameOfState` throws for a state code that is not listed. Checking every code here
        // fails the load, so that showing the page later cannot throw.
        [
          options.qualifying_license_state_code,
          ...awaitingPayment.requests.map(
            (request) => request.remote_state_code,
          ),
        ].forEach((code) => nameOfState(states, code));
        if (awaitingPayment.requests.length === 0) {
          router.replace("/dashboard");
        } else if (isLatestRequest) {
          setLoaded({
            requests: awaitingPayment.requests,
            totalCents: awaitingPayment.total_cents,
            options,
            states,
          });
        }
      })
      .catch((error: unknown) => {
        if (
          error instanceof ApiError &&
          error.code === "NOT_ELIGIBLE_FOR_PRIVILEGES"
        ) {
          router.replace("/dashboard");
        } else if (isLatestRequest) {
          setFailed(true);
        }
      });
    return () => {
      isLatestRequest = false;
    };
  }, [router]);

  return (
    <PrivilegePage step={2} failed={failed}>
      {loaded && (
        <CheckoutForm
          requests={loaded.requests}
          totalCents={loaded.totalCents}
          options={loaded.options}
          states={loaded.states}
        />
      )}
    </PrivilegePage>
  );
}

/** Step 3 of applying for privileges: review and pay. */
export default function Page() {
  return (
    <ProtectedRoute>
      <CheckoutPage />
    </ProtectedRoute>
  );
}

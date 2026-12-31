"use client";

import {
  Button,
  ProcessList,
  ProcessListHeading,
  ProcessListItem,
} from "@trussworks/react-uswds";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import PrivilegePage from "src/app/privileges/PrivilegePage";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { ApiError } from "src/lib/apiError";
import { formatDate } from "src/lib/dates";
import { PrivilegeOptions, loadPrivilegeOptions } from "src/lib/privileges";

/** How applying for privileges works, and what to have ready. A PA who cannot apply is sent to the dashboard, which says why. */
function IntroPage() {
  const { t } = useTranslation("privileges");
  const router = useRouter();
  const [options, setOptions] = useState<PrivilegeOptions | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    loadPrivilegeOptions()
      .then((loaded) => {
        if (isLatestRequest) setOptions(loaded);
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

  const stepMessageKeys = ["step1", "step2", "step3", "step4"] as const;
  return (
    <PrivilegePage failed={failed}>
      {options && (
        <>
          <PageHeading title={t("intro.title")} />
          <h2>{t("intro.howHeading")}</h2>
          <p>
            {t("intro.eligible", { date: formatDate(options.eligible_since) })}
          </p>
          <ProcessList>
            {stepMessageKeys.map((step) => (
              <ProcessListItem key={step}>
                <ProcessListHeading
                  type="p"
                  className="font-sans-md text-normal"
                >
                  {t(`intro.${step}`)}
                </ProcessListHeading>
              </ProcessListItem>
            ))}
          </ProcessList>
          <p className="text-bold">{t("intro.haveReady")}</p>
          <ul className="usa-list">
            <li>{t("intro.readyCard")}</li>
            <li>{t("intro.readyProof")}</li>
          </ul>
          <Button
            type="button"
            onClick={() => router.push("/privileges/states")}
          >
            {t("intro.start")}
          </Button>
        </>
      )}
    </PrivilegePage>
  );
}

/** The start of applying for privileges. */
export default function Page() {
  return (
    <ProtectedRoute>
      <IntroPage />
    </ProtectedRoute>
  );
}

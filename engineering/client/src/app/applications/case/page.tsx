"use client";

import { Suspense, useState } from "react";

import CaseView from "src/app/applications/case/CaseView";
import LicenseEntryForm from "src/app/applications/case/LicenseEntryForm";
import ReviewForm from "src/app/applications/case/ReviewForm";
import { useApplicationCase } from "src/app/applications/case/useApplicationCase";
import ProtectedRoute from "src/components/ProtectedRoute";

/** One application. Staff who may review it now get the review form under it, and a form to enter the license when their state has no record of the number the PA gave. */
function ApplicationCasePage() {
  // Each saved license loads the application again, to show the state's new record.
  const [licensesSaved, setLicensesSaved] = useState(0);
  return (
    <CaseView
      outcome={useApplicationCase(licensesSaved)}
      renderUnderNotices={(application, stateCode, stateName) =>
        application.may_review &&
        !application.license.on_record &&
        application.license.claimed_number && (
          <LicenseEntryForm
            licenseNumber={application.license.claimed_number}
            stateCode={stateCode}
            stateName={stateName}
            onSaved={() => setLicensesSaved((saved) => saved + 1)}
          />
        )
      }
    >
      {(application, stateCode, stateName) =>
        application.may_review && (
          <ReviewForm
            application={application}
            stateCode={stateCode}
            stateName={stateName}
          />
        )
      }
    </CaseView>
  );
}

/** The page where a state's staff read one application and record their decision on it. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <ApplicationCasePage />
      </Suspense>
    </ProtectedRoute>
  );
}

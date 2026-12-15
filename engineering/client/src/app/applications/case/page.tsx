"use client";

import { Suspense } from "react";

import CaseView from "src/app/applications/case/CaseView";
import ReviewForm from "src/app/applications/case/ReviewForm";
import { useApplicationCase } from "src/app/applications/case/useApplicationCase";
import ProtectedRoute from "src/components/ProtectedRoute";

/** One application, with the review form under it for staff who may review it now. */
function ApplicationCasePage() {
  return (
    <CaseView outcome={useApplicationCase()}>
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

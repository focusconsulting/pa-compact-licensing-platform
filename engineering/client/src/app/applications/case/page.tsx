"use client";

import { Suspense } from "react";

import CaseView from "src/app/applications/case/CaseView";
import { useApplicationCase } from "src/app/applications/case/useApplicationCase";
import ProtectedRoute from "src/components/ProtectedRoute";

/** One application, read-only. */
function ApplicationCasePage() {
  return <CaseView outcome={useApplicationCase()} />;
}

/** The page where a state's staff read one application. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <ApplicationCasePage />
      </Suspense>
    </ProtectedRoute>
  );
}

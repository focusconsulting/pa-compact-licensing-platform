import { Button } from "@trussworks/react-uswds";
import { ReactNode } from "react";

export interface ThreadFile {
  id: string;
  /** The file's name with its type and size, such as "transcript.pdf (PDF, 180 KB)". */
  label: string;
}

export interface ThreadEntry {
  /** The time the state asked. */
  key: string;
  /** Who asked and when, such as "You asked on Oct 19, 2026". */
  askedLine: string;
  note: ReactNode;
  /** Who replied and when, or that there is no reply yet. */
  repliedLine: string;
  reply?: ReactNode;
  files: ThreadFile[];
  /** What the state can do about a request the PA did not answer in time. */
  nextStep?: ReactNode;
}

export interface InformationRequestThreadProps {
  entries: ThreadEntry[];
  onOpenFile: (file: ThreadFile) => void;
}

/** Each request a state made for more information, with the PA's reply and the files sent with it. */
export default function InformationRequestThread({
  entries,
  onOpenFile,
}: InformationRequestThreadProps) {
  return (
    <ol className="usa-list usa-list--unstyled">
      {entries.map((entry) => (
        <li key={entry.key} className="margin-bottom-3">
          <p className="margin-bottom-05 text-bold">{entry.askedLine}</p>
          <p className="margin-top-0">{entry.note}</p>
          <p className="margin-bottom-05 text-bold">{entry.repliedLine}</p>
          {entry.reply && <p className="margin-top-0">{entry.reply}</p>}
          {entry.files.map((file) => (
            <p key={file.id} className="margin-y-05">
              <Button type="button" unstyled onClick={() => onOpenFile(file)}>
                {file.label}
              </Button>
            </p>
          ))}
          {entry.nextStep}
        </li>
      ))}
    </ol>
  );
}

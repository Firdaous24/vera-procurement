export type DocumentBlock =
  | { kind: "paragraph"; text: string }
  | { kind: "bullets"; items: string[] }
  | { kind: "table"; columns: string[]; rows: string[][] };

export type DocumentPassage = {
  id: string;
  /** Shown before a passage that a person still has to check. */
  note: string | null;
  blocks: DocumentBlock[];
};

export type DocumentSection = {
  id: string;
  title: string;
  passages: DocumentPassage[];
};

/** One stored version, as shown on screen and written in the files. */
export type SpecificationDocument = {
  title: string;
  reference: string;
  details: Array<{ label: string; value: string }>;
  sections: DocumentSection[];
};

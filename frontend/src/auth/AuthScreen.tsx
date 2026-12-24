import type { ReactNode } from "react";
import { usePageTitle } from "../design/headerSlot";
import { Scenery } from "../design/Scenery";
import { Vera, type Mood } from "../design/Vera";

/** The frame of the screens shown before the application. */
export function AuthScreen({
  title,
  intro,
  mood,
  alert = false,
  children
}: {
  title: string;
  intro: string;
  mood?: Mood;
  alert?: boolean;
  children: ReactNode;
}) {
  usePageTitle(title);
  return (
    <main className="shell">
      <Scenery stars />
      <div className="v door">
        <Vera mood={mood} />
        <section className="sheet" role={alert ? "alert" : undefined}>
          <h1 className="big">{title}</h1>
          <p className="lead">{intro}</p>
          {children}
        </section>
      </div>
    </main>
  );
}

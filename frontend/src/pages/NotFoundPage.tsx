import { usePageTitle } from "../design/headerSlot";
import { Blank, ButtonLink } from "../design/ui";
import { texts } from "../texts";

export function NotFoundPage() {
  usePageTitle(texts.notFound.title);
  return (
    <div className="v page">
      <section className="sheet">
        <Blank title={texts.notFound.title} action={<ButtonLink to="/">{texts.notFound.back}</ButtonLink>}>
          {texts.notFound.detail}
        </Blank>
      </section>
    </div>
  );
}

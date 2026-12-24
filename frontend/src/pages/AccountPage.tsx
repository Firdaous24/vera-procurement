import { useAuthSession } from "../auth/AuthContext";
import { ChangePasswordForm } from "../auth/ChangePasswordForm";
import { showMessage } from "../design/toastStore";
import { PageHead } from "../design/Vera";
import { texts } from "../texts";

const t = texts.account;

export function AccountPage() {
  const { user, onSessionChanged } = useAuthSession();
  return (
    <div className="v page">
      <PageHead title={t.title} sentence={t.sentence} />
      <section className="sheet account" aria-label={t.title}>
        <div>
          <h2 className="title">{t.profile}</h2>
          <dl className="facts">
            <dt>{t.name}</dt>
            <dd>{user.display_name}</dd>
            <dt>{t.email}</dt>
            <dd>{user.email ?? texts.common.notProvided}</dd>
            <dt>{t.roles}</dt>
            <dd>{user.role_label || t.noRole}</dd>
          </dl>
          <p className="quiet">{t.askAdmin}</p>
        </div>
        <div>
          <h2 className="title">{t.password}</h2>
          <p className="quiet">{t.passwordHint}</p>
          <ChangePasswordForm
            onChanged={(session) => {
              onSessionChanged(session);
              showMessage(t.passwordChanged);
            }}
          />
        </div>
      </section>
    </div>
  );
}

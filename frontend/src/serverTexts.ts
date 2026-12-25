/**
 * The server keeps its automatic remarks in English, inside stored records.
 * They are put in French here, by their exact text or their form. A sentence
 * that is not known is shown as it is: nothing is hidden.
 */

const fields: Record<string, string> = {
  supplier_name: "nom du fournisseur",
  supplier_email: "adresse du fournisseur",
  supplier_phone: "téléphone du fournisseur",
  contact_name: "contact",
  quotation_reference: "référence de l'offre",
  tender_reference: "référence de l'appel d'offres",
  total_price: "prix total",
  subtotal: "sous-total",
  tax_amount: "montant de la taxe",
  currency: "devise",
  delivery_lead_time: "délai de livraison",
  warranty: "garantie",
  payment_terms: "conditions de paiement",
  offer_validity: "validité de l'offre",
  incoterm: "Incoterm",
  country_of_origin: "pays d'origine",
  source_attachment_ids: "pièce jointe",
  attachment_evidence_presence: "pièce jointe fournie",
  response_completeness: "offre complète"
};

const criteria: Record<string, string> = {
  "Commercial price": "Prix",
  "Attachment evidence presence": "Pièce jointe fournie",
  "Delivery lead time": "Délai de livraison",
  Warranty: "Garantie",
  "Payment terms": "Conditions de paiement",
  "Offer validity": "Validité de l'offre",
  "Supplier completeness": "Offre complète",
  "Required currency": "Devise demandée",
  "Required Incoterm": "Incoterm demandé",
  "Required country of origin": "Pays d'origine demandé"
};

const sentences: Record<string, string> = {
  // Accounts and rights
  "Incorrect email or password.": "L'adresse ou le mot de passe est incorrect.",
  "Authentication is required.": "Connectez-vous pour continuer.",
  "Your session has expired.": "Votre session a expiré. Reconnectez-vous.",
  "Current password is incorrect.": "Le mot de passe actuel est incorrect.",
  "Choose a password different from the current one.": "Choisissez un mot de passe différent de l'actuel.",
  "Password is too repetitive.": "Ce mot de passe répète trop les mêmes caractères.",
  "Password must not contain your email name.": "Le mot de passe ne doit pas contenir le début de votre adresse e-mail.",
  "Enter a valid email address.": "Saisissez une adresse e-mail valide.",
  "An account already uses this email.": "Un compte utilise déjà cette adresse e-mail.",
  "Account not found.": "Ce compte n'existe plus.",
  "You cannot deactivate your own account.": "Vous ne pouvez pas désactiver votre propre compte.",
  "Use the change password form for your own account.": "Changez votre propre mot de passe depuis la page Mon compte.",
  "At least one active administrator is required.": "Il faut garder au moins un administrateur actif.",
  "Too many attempts. Try again in 15 minutes.": "Trop d'essais. Réessayez dans 15 minutes.",
  "Name must contain 1 to 100 characters.": "Le nom doit contenir de 1 à 100 caractères.",
  "Unknown role.": "Ce rôle n'existe pas.",
  "Select at least one role.": "Choisissez au moins un rôle.",
  "Insufficient permission.": "Vos rôles ne permettent pas cette opération.",
  "Request origin is not allowed.": "Cette adresse n'est pas autorisée par le serveur.",
  "Invalid or missing CSRF token.": "La page est ouverte depuis trop longtemps. Rechargez-la.",
  // Writing and saving
  "Only the person who created this tender can change it.": "Seule la personne qui a créé ce dossier peut le modifier.",
  "Submit the specification version to request its approval.": "Soumettez d'abord cette version à la validation.",
  "Only the latest finished version can be saved as a tender.": "Seule la dernière version terminée peut être enregistrée.",
  "A newer version of this specification exists.": "Une version plus récente de ce texte existe.",
  "The configured LLM provider could not complete the request.": "L'assistant de rédaction n'a pas répondu. Réessayez dans un instant.",
  "A critical risk has no mitigation.": "Un risque critique n'a pas de réponse prévue.",
  "Tender reference not found.": "Cet appel d'offres est introuvable.",
  // Scoring of the offers
  "Ask for this decision from the offers of the tender.": "Demandez cette décision depuis les offres du dossier.",
  "This offer is not part of the scoring.": "Cette offre ne fait plus partie du calcul.",
  "Say where this value comes from, or why.": "Indiquez d'où vient cette valeur, ou pourquoi.",
  "At least one complete offer is needed to ask for a decision.": "Il faut au moins une offre complète.",
  "A decision is already expected on these offers.": "Un validateur doit déjà décider sur ces offres.",
  "The choice of the supplier is already decided.": "Le choix du fournisseur est déjà décidé.",
  "These offers cannot be scored yet.": "Ces offres ne peuvent pas encore être notées.",
  "Say whether the offer respects the conditions.": "Indiquez si l'offre respecte les conditions.",
  "Enter a number.": "Saisissez un nombre.",
  "The note goes from 0 to 20.": "La note va de 0 à 20.",
  "This value cannot be entered.": "Cette valeur ne peut pas être saisie.",
  "This value is not possible.": "Cette valeur n'est pas possible.",
  "Request is too large.": "Ce contenu est trop volumineux.",
  // Actions
  "Only open actions can be acknowledged.": "Cette action est déjà prise en compte ou terminée.",
  "Action was already acknowledged by a different user.": "Une autre personne s'occupe déjà de cette action.",
  // Gmail
  "Gmail authorization failed. Reconnect Gmail OAuth and try again.": "L'accord Gmail n'est plus valable. Renouvelez-le.",
  "Gmail API is temporarily unavailable. Try again later.": "Gmail ne répond pas. Réessayez plus tard.",
  "Gmail API is temporarily unreachable. Try again later.": "Gmail ne répond pas. Réessayez plus tard.",
  "Gmail rate limit reached. Try again later.": "Gmail a reçu trop de demandes. Réessayez plus tard.",
  "Gmail returned an unreadable response. Try again later.": "La réponse de Gmail est illisible. Réessayez plus tard.",
  // Reading of the offers
  "Conflicting currencies were detected; currency was left missing.": "Plusieurs devises ont été trouvées. La devise n'a pas été retenue.",
  "Ambiguous amount format was skipped.": "Un montant était écrit de façon ambiguë. Il n'a pas été retenu.",
  "Negative amount values are not supported.": "Un montant négatif n'a pas été retenu.",
  "Malformed amount value was skipped.": "Un montant illisible n'a pas été retenu.",
  "Message classification is below the supplier-response threshold.": "Il n'est pas certain que ce message soit une offre.",
  "Attachment processing limit reached; remaining attachments were skipped.": "Trop de pièces jointes : les dernières n'ont pas été lues.",
  "Attachment could not be processed safely and was skipped.": "Une pièce jointe n'a pas pu être lue.",
  "Unsupported attachment type for deterministic text extraction.": "Ce type de pièce jointe ne peut pas être lu.",
  "PDF is encrypted and cannot be extracted safely.": "Le PDF est protégé. Il n'a pas été lu.",
  "PDF page limit reached; remaining pages were skipped.": "Le PDF est trop long : les dernières pages n'ont pas été lues.",
  "PDF is malformed or unreadable.": "Le PDF est illisible.",
  "PDF contains no extractable embedded text. OCR is not enabled.": "Le PDF est une image. Son texte n'a pas pu être lu.",
  "DOCX is malformed or unreadable.": "Le fichier Word est illisible.",
  "XLSX is malformed or unreadable.": "Le fichier Excel est illisible.",
  "XLSX sheet limit reached; remaining sheets were skipped.": "Trop de feuilles Excel : les dernières n'ont pas été lues.",
  "XLSX formulas were not evaluated; stored values only were extracted.": "Les formules Excel n'ont pas été recalculées. Seules les valeurs enregistrées ont été lues.",
  "CSV content could not be parsed strictly; decoded text was returned.": "Le fichier CSV est mal formé. Son texte a été lu tel quel.",
  "Extracted text was truncated at the configured character limit.": "Le texte est trop long : la fin n'a pas été lue.",
  "Text content contained malformed bytes and was decoded with replacement characters.": "Certains caractères du fichier étaient illisibles.",
  "Processing failed safely. Review configuration and retry.": "Le traitement a échoué. Aucune donnée n'a été modifiée.",
  // Link between an offer and a tender
  "Tender reference was not found in the supplier response.": "La référence de l'appel d'offres n'est pas dans la réponse.",
  "Human assignment is required.": "Une personne doit choisir l'appel d'offres.",
  "Human tender assignment is required before evaluation.": "Une personne doit choisir l'appel d'offres avant l'évaluation.",
  "Supplier response requires human tender assignment before evaluation.": "Une personne doit choisir l'appel d'offres avant l'évaluation.",
  "Tender evaluation matrix is missing or unusable; evaluation is pending.": "Les critères d'évaluation manquent. L'évaluation est en attente.",
  "Tender reference was normalized from supplier evidence to an existing tender.": "La référence écrite par le fournisseur a été rapprochée d'un appel d'offres existant.",
  "Multiple existing tenders matched the supplier reference.": "La référence du fournisseur correspond à plusieurs appels d'offres.",
  "Multiple existing tenders were detected in supplier evidence.": "La réponse cite plusieurs appels d'offres.",
  "Supplier referenced a tender that is not present in the VERA Tender Registry.": "Le fournisseur cite un appel d'offres inconnu.",
  "No existing VERA tender could be resolved from supplier evidence.": "Aucun appel d'offres n'a été reconnu dans la réponse.",
  // Written under the former name, in the offers already recorded.
  "Supplier referenced a tender that is not present in the EVA Tender Registry.": "Le fournisseur cite un appel d'offres inconnu.",
  "No existing EVA tender could be resolved from supplier evidence.": "Aucun appel d'offres n'a été reconnu dans la réponse.",
  // Evaluation and comparison
  "Evaluation completed with missing information.": "Il manque des informations dans l'offre.",
  "Not all criterion weight overrides were applied.": "Certains poids de critères n'ont pas été appliqués.",
  "Only one supplier evaluation was available; ranking is informational only.": "Une seule offre est évaluée : il n'y a pas encore de comparaison.",
  "Delivery tie-break was limited because at least one delivery value is missing.": "Au moins un délai de livraison manque.",
  "Warranty tie-break was limited because at least one warranty value is missing.": "Au moins une garantie manque.",
  // Automatic proposal
  "The supplier is ranked first in the deterministic comparison.": "Cette offre arrive en tête de la comparaison automatique.",
  "The supplier has no mandatory evaluation failures.": "Elle remplit toutes les exigences obligatoires vérifiées.",
  "The linked evaluation status allows decision-support recommendation.": "Son évaluation est terminée.",
  "Competitive comparison requires at least two supplier evaluations.": "Il faut au moins deux offres évaluées.",
  "No first-ranked supplier is available.": "Aucune offre n'arrive en tête.",
  "The first-ranked supplier evaluation is missing.": "L'évaluation de l'offre en tête manque.",
  "The first-ranked supplier has mandatory evaluation failures.": "L'offre en tête ne remplit pas une exigence obligatoire.",
  "The first-ranked supplier evaluation status does not allow recommendation.": "L'évaluation de l'offre en tête n'est pas terminée.",
  "The first-ranked supplier identity is missing.": "Le nom du fournisseur en tête manque.",
  "The recommended supplier evaluation completed with warnings.": "L'évaluation de cette offre signale des points à vérifier.",
  "One or more comparison evaluations are missing.": "Une ou plusieurs évaluations manquent.",
  "Comparison evaluation source state is stale; regenerate the comparison before recommendation.": "Les offres ont changé depuis la comparaison. Il faut la refaire.",
  "Comparison evaluation source hash is missing; regenerate the comparison before recommendation.": "La comparaison est ancienne. Il faut la refaire.",
  // Workflow
  "The workflow is already running.": "Ce traitement est déjà en cours.",
  "Specification generation service is unavailable; using existing workflow references only.": "La rédaction n'était pas disponible à cette étape.",
  "Procurement discovery is not ready for specification generation.": "Les réponses ne suffisent pas encore pour rédiger.",
  "Procurement discovery is incomplete; specification generation is blocked.": "Les réponses ne suffisent pas encore pour rédiger.",
  "No valid supplier evaluations are available for recommendation.": "Aucune offre évaluée ne permet une proposition.",
  "Validation service is unavailable; workflow cannot verify approval.": "La décision n'a pas pu être vérifiée.",
  "Human validation record is missing; workflow cannot continue.": "La demande de décision est introuvable.",
  "Human validation record does not belong to this workflow.": "La demande de décision concerne un autre dossier.",
  // State of a file
  validation_record_missing: "La demande de décision liée à ce dossier est introuvable.",
  final_decision_linked_to_non_latest_pipeline_run: "L'attribution concerne un traitement plus ancien que le dernier.",
  completed_pipeline_without_ranking_snapshot: "Le dernier traitement est terminé, mais aucune comparaison n'est enregistrée.",
  manual_assignment_required: "Une offre doit être rattachée à un appel d'offres."
};

const states: Record<string, string> = {
  pending: "en attente",
  approved: "approuvée",
  rejected: "refusée",
  changes_requested: "à modifier"
};

const patterns: Array<[RegExp, (...parts: string[]) => string]> = [
  [/^Password must contain (\d+) to (\d+) characters\.$/, (least, most) => `Le mot de passe doit contenir de ${least} à ${most} caractères.`],
  [/^Cannot \w+ (?:a \w+ action|action from state \w+)\.$/, () => "L'état de cette action a changé. Rechargez la page."],
  [/^Tender action not found/, () => "Cette action n'existe plus."],
  [/^Missing Gmail OAuth configuration/, () => "Les réglages de Gmail manquent sur le serveur."],
  [/^Price comparison was skipped/, () => "Les prix ne sont pas comparables : un prix manque ou les devises sont différentes."],
  [/^Conflicting (\w+) values were detected; field was left missing\.$/, (name) => `Plusieurs valeurs trouvées pour « ${fieldName(name)} ». Aucune n'a été retenue.`],
  [/^Attachment (.+) was skipped: \w+\.$/, (name) => `La pièce jointe ${name} n'a pas été lue.`],
  [/^XLSX (?:row|column) limit reached for sheet (.+); remaining \w+ were skipped\.$/, (name) => `La feuille Excel ${name} est trop grande : la fin n'a pas été lue.`],
  [/^Text content was decoded with fallback encoding (.+)\.$/, () => "Certains accents du fichier peuvent être mal lus."],
  [
    /^Supplier response was manually assigned to tender ([^ ]+)\.(?: Reason: (.*))?$/,
    (reference, reason) => `Offre rattachée à la main à ${reference}.${reason ? ` Motif : ${reason}` : ""}`
  ],
  [/^Mandatory criterion failed: (\w+)\.$/, (name) => `Exigence obligatoire non remplie : ${fieldName(name)}.`],
  [/^Human validation status is (\w+); workflow cannot complete\.$/, (state) => `La décision est ${states[state] ?? state}. Le dossier ne peut pas être terminé.`],
  [/^Workflow \S+ stopped at \w+\. It can be resumed\.$/, () => "Une étape a échoué. Ce qui était terminé est conservé : vous pouvez relancer la suite."],
  [/^Response completeness is ([\d.]+)%; missing: none\.$/, () => "Toutes les informations demandées sont présentes."],
  [/^Response completeness is ([\d.]+)%; missing: (.+)\.$/, (_, missing) => `Il manque : ${missing.split(", ").map(fieldName).join(", ")}.`],
  [/^.+ is missing\.$/, () => "Information absente de l'offre."],
  [/^.+ is mandatory and missing\.$/, () => "Information obligatoire absente de l'offre."],
  [/^.+ is present\.$/, () => "Information présente dans l'offre."],
  [/^.+ does not match the required value\.$/, () => "Différent de ce qui est demandé."],
  [/^.+ matches the required value\.$/, () => "Conforme à ce qui est demandé."],
  [/^.+ is not in the allowed values\.$/, () => "Hors des valeurs acceptées."],
  [/^.+ is in the allowed values\.$/, () => "Parmi les valeurs acceptées."],
  [/^.+ cannot be compared safely\.$/, () => "La valeur ne peut pas être comparée."],
  [/^.+ is ([\d.]+) days, maximum accepted is ([\d.]+) days\.$/, (value, limit) => `${number(value)} jours proposés, ${number(limit)} jours au maximum.`],
  [/^.+ is ([\d.]+), maximum accepted is ([\d.]+)\.$/, (value, limit) => `${number(value)} proposé, ${number(limit)} au maximum.`],
  [/^.+ is ([\d.]+), minimum required is ([\d.]+)\.$/, (value, limit) => `${number(value)} proposé, ${number(limit)} au minimum.`]
];

function number(value: string): string {
  return new Intl.NumberFormat("fr-FR").format(Number(value));
}

/** A field of an offer, in lower case. */
export function fieldName(id: string): string {
  return fields[id] ?? id.replaceAll("_", " ");
}

export function criterionName(name: string): string {
  return criteria[name] ?? name;
}

/** A remark written by the server, in French when it is known. */
export function serverText(text: string): string {
  const known = sentences[text];
  if (known) return known;
  for (const [form, write] of patterns) {
    const match = form.exec(text);
    if (match) return write(...match.slice(1));
  }
  return text;
}

const units: Record<string, string> = { day: "jours", week: "semaines", month: "mois", year: "ans" };

/** A length of time read in an offer: "10 days" becomes "10 jours". */
export function durationText(text: string): string {
  const match = /^(\d+)\s*(business |working )?(day|week|month|year)s?$/i.exec(text.trim());
  if (!match) return text;
  const unit = units[match[3].toLowerCase()];
  return `${match[1]} ${match[1] === "1" ? unit.replace(/^(jour|semaine|an)s$/, "$1") : unit}${match[2] ? " ouvrés" : ""}`;
}

/** Several remarks, without the ones that say the same thing. */
export function serverTexts(items: string[]): string[] {
  return [...new Set(items.filter(Boolean).map(serverText))];
}

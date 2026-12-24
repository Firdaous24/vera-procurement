/** Every French text shown by the redesigned screens, in one place. */
export const texts = {
  common: {
    retry: "Réessayer",
    loading: "Chargement…",
    unavailable: "Indisponible",
    notProvided: "Non précisé",
    previous: "Page précédente",
    next: "Page suivante",
    page: (page: number, pages: number) => `Page ${page} sur ${pages}`,
    offline: "Le serveur ne répond pas. Réessayez dans un instant.",
    unknownError: "La demande n'a pas abouti."
  },
  approvals: {
    title: "À valider",
    intro: "Les documents et les choix de fournisseur qui attendent une décision.",
    groups: { pending: "En attente", decided: "Déjà traitées" },
    empty: { pending: "Aucune décision n'est attendue.", decided: "Aucune décision enregistrée pour l'instant." },
    kinds: {
      specification: "Cahier des charges",
      supplier_choice: "Choix du fournisseur",
      other: "Autre demande"
    },
    steps: { decide: "Décision attendue", award: "Attribution à enregistrer" },
    statuses: {
      pending: "En attente",
      approved: "Approuvé",
      changes_requested: "Modifications demandées",
      rejected: "Refusé"
    } as Record<string, string>,
    awards: {
      awarded: "Marché attribué",
      negotiation_required: "Négociation nécessaire",
      rejected: "Aucune offre retenue",
      tender_relaunched: "Appel d'offres relancé",
      cancelled: "Marché annulé"
    } as Record<string, string>,
    supplierTitle: (reference: string | null) => `Fournisseur pour ${reference ?? "un dossier sans référence"}`,
    requestedBy: (name: string, date: string) => `Demandé par ${name}, le ${date}`,
    decidedBy: (name: string, date: string) => `Par ${name}, le ${date}`,
    unknownRequester: "une personne non enregistrée",
    version: (number: number) => `Version ${number}`,
    ownRequest: "À traiter par une autre personne : cette demande est la vôtre.",
    document: "Texte soumis",
    documentError: "Le texte soumis n'a pas pu être lu. Aucune décision n'est possible sans lui.",
    offers: "Offres reçues",
    noOffers: "Les offres liées à cette demande ne sont pas disponibles.",
    offerColumns: ["Fournisseur", "Prix", "Délai", "Garantie", "Exigences non remplies"],
    days: (value: number) => `${value} jours`,
    months: (value: number) => `${value} mois`,
    proposed: "Proposition automatique à vérifier",
    proposal: (name: string) => `Proposition automatique à vérifier : ${name}. Comparez les offres avant de décider.`,
    warnings: "Points signalés",
    openTender: "Voir le dossier et les offres",
    decision: "Votre décision",
    choices: {
      approved: "Approuver",
      changes_requested: "Demander des modifications",
      rejected: "Refuser"
    },
    reason: "Motif (obligatoire)",
    comment: "Commentaire (facultatif)",
    signature: (name: string) => `La décision sera enregistrée au nom de ${name}. Elle est définitive.`,
    submit: "Enregistrer la décision",
    saving: "Enregistrement…",
    awardTitle: "Attribution du marché",
    awardIntro: "Le choix est approuvé. Il reste à enregistrer la décision finale.",
    awardSubmit: "Enregistrer l'attribution",
    supplier: "Fournisseur retenu",
    chooseSupplier: "Choisir un fournisseur",
    recorded: "Décision enregistrée.",
    awardRecorded: "Attribution enregistrée.",
    workflowStopped:
      "La décision est enregistrée, mais la suite du dossier n'a pas repris. Vous pouvez la relancer sans décider de nouveau.",
    resume: "Relancer la suite"
  }
};

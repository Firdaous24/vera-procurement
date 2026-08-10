import type {
  BuildDocumentInput,
  EvaluationMatrixRow,
  InternalTraceabilityRecord,
  MilestoneRow,
  ProcurementAnswers,
  ProfessionalProcurementDocument,
  ProfessionalSection,
  RaciRow,
  RiskMatrixRow
} from "./documentTypes";

const DEFAULT_TEXT = "À préciser lors de la revue fonctionnelle et technique.";

export function buildProfessionalProcurementDocument({
  answers,
  followUp,
  tenderReference
}: BuildDocumentInput): ProfessionalProcurementDocument {
  const generationDate = new Date().toISOString();
  const title = `Cahier des charges - ${value(answers.category, "Consultation fournisseur")}`;

  return {
    title,
    subtitle:
      "Expression détaillée des besoins, exigences de consultation et modalités d'évaluation des offres",
    tenderReference,
    generationDate,
    version: "Version 1.0 - Projet soumis à validation",
    language: "fr",
    classification: "Document de consultation - projet",
    controlRows: [
      ["Référence du dossier", tenderReference],
      ["Objet", title],
      ["Version", "Version 1.0 - Projet soumis à validation"],
      ["Date de génération", formatDate(generationDate)],
      ["Direction demanderesse", extractDepartment(answers.business_context)],
      ["Catégorie d'achat", value(answers.category)]
    ].map(([label, rowValue]) => ({ label, value: rowValue })),
    sections: buildSections(answers, followUp)
  };
}

export function buildInternalTraceabilityRecord({
  response
}: BuildDocumentInput): InternalTraceabilityRecord {
  return {
    requestId: response.metadata.request_id,
    sourceIds: response.source_ids,
    confidenceScore: response.confidence_score,
    provider: response.llm_response?.provider ?? null,
    model: response.llm_response?.model ?? null,
    retrievalMethod: response.metadata.retrieval_method,
    promptType: response.metadata.prompt_type,
    generationTimestamp: response.metadata.created_at,
    validationStatus: "draft_for_human_review"
  };
}

function buildSections(answers: ProcurementAnswers, followUp: string): ProfessionalSection[] {
  const evaluation = evaluationRows(answers.evaluation);
  const risks = riskRows(answers, followUp);
  const milestones = milestoneRows(answers);

  const sections: ProfessionalSection[] = [
    {
      id: "executive-summary",
      number: "1",
      title: "Résumé exécutif",
      type: "narrative",
      blocks: [
        {
          kind: "paragraph",
          text:
            `Le présent cahier des charges a pour objet de définir les exigences fonctionnelles, techniques, organisationnelles et contractuelles relatives à ${lower(value(answers.category, "la consultation envisagée"))}. ` +
            `Il formalise le besoin exprimé par ${extractDepartment(answers.business_context)} et constitue la base de préparation des offres par les soumissionnaires.`
        },
        {
          kind: "paragraph",
          text:
            "Le document vise à garantir une compréhension commune du périmètre attendu, des obligations du titulaire, des livrables à produire, des critères de recevabilité et des modalités d'évaluation. Les offres devront répondre de manière argumentée à chaque exigence et préciser toute réserve ou hypothèse susceptible d'avoir un impact sur le prix, le délai ou la qualité de service."
        }
      ]
    },
    {
      id: "introduction",
      number: "2",
      title: "Introduction et contexte",
      type: "narrative",
      blocks: [
        {
          kind: "paragraph",
          text:
            `La demande s'inscrit dans le contexte suivant : ${sentence(value(answers.business_context))} ` +
            "La consultation doit permettre d'identifier un fournisseur capable d'apporter une réponse complète, maîtrisée et conforme aux contraintes opérationnelles de l'organisation."
        },
        {
          kind: "paragraph",
          text:
            "Les soumissionnaires sont invités à présenter une offre claire, structurée et directement exploitable par les équipes métiers, techniques et achats. Les réponses devront distinguer les engagements fermes, les options, les prérequis client, les exclusions et les conditions commerciales particulières."
        }
      ]
    },
    {
      id: "current-situation",
      number: "3",
      title: "Situation actuelle et enjeux du projet",
      type: "list",
      blocks: [
        {
          kind: "paragraph",
          text:
            "La situation actuelle fait apparaître un besoin de sécurisation, de standardisation et de continuité de service. Le futur titulaire devra proposer une solution compatible avec les usages métiers et les exigences de gouvernance décrites dans le présent document."
        },
        {
          kind: "bullets",
          items: [
            "Assurer la disponibilité des biens ou services dans les délais attendus.",
            "Garantir la conformité des fournitures ou prestations avec les exigences obligatoires.",
            "Réduire les risques de non-conformité, de retard de livraison et de surcoût.",
            "Mettre à disposition une documentation claire facilitant la réception, l'exploitation et le support."
          ]
        }
      ]
    },
    {
      id: "objectives",
      number: "4",
      title: "Objectifs et bénéfices attendus",
      type: "list",
      blocks: [
        {
          kind: "bullets",
          items: [
            `Répondre au besoin métier suivant : ${sentence(value(answers.business_context))}`,
            "Obtenir une offre techniquement conforme, financièrement lisible et contractuellement maîtrisée.",
            "Disposer d'engagements mesurables en matière de qualité, de délai, de support et de garantie.",
            "Faciliter la comparaison objective des offres au moyen d'une grille d'évaluation pondérée."
          ]
        },
        {
          kind: "paragraph",
          text:
            "Les bénéfices attendus portent à la fois sur la performance opérationnelle, la maîtrise budgétaire, la réduction des risques fournisseurs et la capacité à contractualiser sur des engagements vérifiables."
        }
      ]
    },
    {
      id: "scope",
      number: "5",
      title: "Périmètre de la consultation",
      type: "narrative",
      blocks: [
        {
          kind: "paragraph",
          text: `Le périmètre couvre les fournitures, prestations et services suivants : ${sentence(value(answers.scope))}`
        },
        {
          kind: "bullets",
          items: [
            "Fourniture des biens, licences, services ou prestations explicitement mentionnés dans le besoin.",
            "Livraison, mise à disposition ou démarrage selon le calendrier attendu.",
            "Remise de la documentation technique, administrative et commerciale nécessaire à l'analyse de l'offre.",
            "Accompagnement à la réception et traitement des réserves éventuelles."
          ]
        }
      ]
    },
    {
      id: "out-of-scope",
      number: "6",
      title: "Hors périmètre, hypothèses et contraintes",
      type: "list",
      blocks: [
        {
          kind: "paragraph",
          text:
            "Tout élément non explicitement inclus dans l'offre du soumissionnaire sera réputé exclu. Les exclusions, dépendances et hypothèses devront être indiquées dans une section dédiée de la réponse fournisseur."
        },
        {
          kind: "bullets",
          items: compact([
            "Les options commerciales devront être séparées de l'offre de base.",
            "Les prérequis client doivent être listés avec leur impact éventuel sur les délais.",
            answers.budget ? `Contrainte budgétaire connue : ${answers.budget}` : "Le budget devra être confirmé ou détaillé dans l'analyse commerciale.",
            followUp || "Aucune hypothèse complémentaire n'a été fournie à ce stade."
          ])
        }
      ]
    },
    {
      id: "stakeholders",
      number: "7",
      title: "Parties prenantes et gouvernance",
      type: "governance",
      blocks: [
        {
          kind: "paragraph",
          text:
            "La gouvernance de la consultation repose sur une séparation claire des rôles entre le demandeur métier, l'équipe achats, les référents techniques, les fonctions de contrôle et le futur titulaire."
        },
        { kind: "raci", rows: raciRows() }
      ]
    },
    {
      id: "functional-requirements",
      number: "8",
      title: "Exigences fonctionnelles",
      type: "requirements",
      blocks: [
        {
          kind: "paragraph",
          text:
            "Les exigences fonctionnelles décrivent les résultats attendus du point de vue des utilisateurs et des processus métier. Le titulaire devra démontrer la conformité de son offre au moyen d'une matrice de conformité."
        },
        {
          kind: "checklist",
          items: requirementItems(answers.requirements, [
            "Capacité à répondre aux usages métier décrits dans le contexte.",
            "Simplicité de prise en main par les utilisateurs concernés.",
            "Compatibilité avec les contraintes d'exploitation et de support de l'organisation."
          ])
        }
      ]
    },
    {
      id: "technical-requirements",
      number: "9",
      title: "Exigences techniques",
      type: "technical",
      blocks: [
        {
          kind: "paragraph",
          text:
            "Les équipements, logiciels ou prestations proposés devront garantir un niveau de performance compatible avec les usages métiers décrits ci-après. Les caractéristiques minimales devront être justifiées par des fiches techniques ou documents équivalents."
        },
        {
          kind: "table",
          caption: "Spécifications techniques minimales",
          columns: ["Domaine", "Exigence attendue", "Preuve demandée"],
          rows: technicalRows(answers.requirements)
        }
      ]
    },
    {
      id: "security-compliance",
      number: "10",
      title: "Sécurité, conformité et exigences administratives",
      type: "security",
      blocks: [
        {
          kind: "paragraph",
          text:
            "Le titulaire devra respecter les exigences de sécurité, de confidentialité et de conformité applicables au périmètre. Toute sous-traitance, transfert de données ou dépendance critique devra être déclaré dans l'offre."
        },
        {
          kind: "bullets",
          items: compact([
            value(answers.governance, "Fournir les attestations administratives, certificats et références nécessaires à la recevabilité de l'offre."),
            "Décrire les mesures de protection des données et de confidentialité.",
            "Signaler toute réserve relative aux clauses administratives, juridiques ou de conformité.",
            "Fournir une matrice de conformité couvrant les exigences obligatoires."
          ])
        }
      ]
    },
    {
      id: "target-architecture",
      number: "11",
      title: "Organisation cible et schéma de mise en œuvre",
      type: "planning",
      blocks: [
        {
          kind: "paragraph",
          text:
            "La mise en œuvre devra être organisée selon un enchaînement simple et contrôlable, depuis la notification de commande jusqu'à la réception finale. Le soumissionnaire pourra proposer un schéma plus détaillé si la nature de son offre le justifie."
        },
        {
          kind: "diagram",
          title: "Chaîne de mise en œuvre attendue",
          steps: ["Notification", "Préparation", "Livraison / déploiement", "Contrôle de conformité", "Réception", "Support"]
        }
      ]
    },
    {
      id: "service-levels",
      number: "12",
      title: "Niveaux de service, garantie et support",
      type: "requirements",
      blocks: [
        {
          kind: "paragraph",
          text:
            "Le titulaire devra préciser les engagements de support, les délais de réponse, les modalités d'escalade, les conditions de garantie et les responsabilités respectives des parties pendant toute la durée contractuelle."
        },
        {
          kind: "checklist",
          items: [
            "Durée et périmètre de garantie clairement indiqués.",
            "Modalités de remplacement, réparation ou correction documentées.",
            "Contacts de support et procédure d'escalade fournis.",
            "Engagements de délai exprimés de manière mesurable."
          ]
        }
      ]
    },
    {
      id: "deliverables",
      number: "13",
      title: "Livrables attendus",
      type: "requirements",
      blocks: [
        {
          kind: "checklist",
          items: [
            "Offre technique détaillée.",
            "Offre financière complète et signée.",
            "Matrice de conformité exigence par exigence.",
            "Planning de livraison ou de réalisation.",
            "Documents administratifs et certificats requis.",
            "Conditions de garantie, support et maintenance.",
            "Références ou expériences comparables lorsque disponibles."
          ]
        }
      ]
    },
    {
      id: "planning",
      number: "14",
      title: "Planning prévisionnel et jalons",
      type: "planning",
      blocks: [
        {
          kind: "paragraph",
          text: `Le calendrier cible est le suivant : ${sentence(value(answers.timeline))}`
        },
        { kind: "milestones", rows: milestones }
      ]
    },
    {
      id: "acceptance",
      number: "15",
      title: "Critères d'acceptation, tests et validation",
      type: "requirements",
      blocks: [
        {
          kind: "paragraph",
          text:
            "La réception sera prononcée après vérification de la conformité documentaire, technique, fonctionnelle et commerciale de la prestation. Les réserves constatées devront faire l'objet d'un plan de correction."
        },
        {
          kind: "checklist",
          items: [
            "Conformité aux exigences obligatoires.",
            "Respect des quantités, références, délais et lieux de livraison.",
            "Remise des documents exigés.",
            "Validation par les parties prenantes désignées.",
            "Levée des réserves dans un délai compatible avec les contraintes métier."
          ]
        }
      ]
    },
    {
      id: "risk-register",
      number: "16",
      title: "Registre des risques",
      type: "risk",
      blocks: [
        {
          kind: "paragraph",
          text:
            "Les risques ci-dessous devront être pris en compte par les soumissionnaires. Chaque offre devra préciser les mesures de prévention et de mitigation proposées."
        },
        { kind: "riskMatrix", rows: risks }
      ]
    },
    {
      id: "commercial",
      number: "17",
      title: "Exigences commerciales et bordereau de prix",
      type: "commercial",
      blocks: [
        {
          kind: "paragraph",
          text:
            "L'offre financière devra être transparente, exhaustive et cohérente avec le périmètre technique. Les prix devront distinguer les coûts unitaires, quantités, taxes, options, frais récurrents et prestations annexes."
        },
        {
          kind: "table",
          caption: "Structure minimale du bordereau de prix",
          columns: ["Poste", "Contenu attendu", "Observation"],
          rows: [
            ["Fournitures ou prestations de base", "Prix unitaires, quantités et total", value(answers.budget, "Budget à confirmer")],
            ["Options", "Éléments facultatifs présentés séparément", "Ne doivent pas conditionner l'offre de base"],
            ["Services associés", "Support, garantie, maintenance, livraison", "Détailler les hypothèses de chiffrage"],
            ["Taxes et frais", "Taxes, droits, transport, frais administratifs", "Indiquer la devise et les conditions de paiement"]
          ]
        }
      ]
    },
    {
      id: "evaluation",
      number: "18",
      title: "Méthode d'évaluation des offres",
      type: "evaluation",
      blocks: [
        {
          kind: "paragraph",
          text:
            "Les offres seront analysées selon une approche multicritère. La notation tiendra compte de la conformité obligatoire, de la qualité technique, du coût global, des délais, du niveau de support et des risques résiduels."
        },
        { kind: "evaluationMatrix", rows: evaluation }
      ]
    },
    {
      id: "submission",
      number: "19",
      title: "Instructions de réponse aux soumissionnaires",
      type: "list",
      blocks: [
        {
          kind: "numbered",
          items: [
            "Remettre une offre technique structurée selon le plan du présent cahier des charges.",
            "Remettre une offre financière séparée, détaillée et cohérente avec le périmètre proposé.",
            "Joindre la matrice de conformité et tous les justificatifs demandés.",
            "Identifier clairement les réserves, exclusions, options et hypothèses.",
            "Respecter la date limite de remise et les modalités de transmission communiquées par l'équipe achats."
          ]
        }
      ]
    },
    {
      id: "conclusion",
      number: "20",
      title: "Conclusion",
      type: "narrative",
      blocks: [
        {
          kind: "paragraph",
          text:
            "Le présent cahier des charges constitue le cadre de référence de la consultation. Il vise à sécuriser la comparaison des offres et à permettre une décision d'achat fondée sur des éléments objectifs, mesurables et documentés."
        },
        {
          kind: "paragraph",
          text:
            "La publication du document et l'attribution éventuelle du marché restent soumises à la validation des parties prenantes habilitées."
        }
      ]
    },
    {
      id: "approval",
      number: "21",
      title: "Validation et signatures",
      type: "approval",
      pageBreakBefore: true,
      blocks: [
        {
          kind: "paragraph",
          text:
            "La présente version doit être revue et validée avant toute diffusion externe. Les signatures ci-dessous matérialisent la validation du périmètre, des exigences et de la méthode d'évaluation."
        },
        {
          kind: "signature",
          rows: [
            { role: "Demandeur métier", name: "", decision: "", date: "" },
            { role: "Responsable achats", name: "", decision: "", date: "" },
            { role: "Référent technique", name: "", decision: "", date: "" },
            { role: "Juridique / conformité", name: "", decision: "", date: "" }
          ]
        }
      ]
    },
    {
      id: "appendix",
      number: "A",
      title: "Annexes et glossaire",
      type: "appendix",
      blocks: [
        {
          kind: "table",
          caption: "Glossaire opérationnel",
          columns: ["Terme", "Définition"],
          rows: [
            ["Soumissionnaire", "Fournisseur invité à présenter une offre."],
            ["Titulaire", "Fournisseur retenu après décision d'attribution."],
            ["Matrice de conformité", "Document indiquant le niveau de réponse à chaque exigence."],
            ["Réception", "Acte de validation des fournitures ou prestations livrées."]
          ]
        }
      ]
    }
  ];

  const majorBreaks = new Set([
    "stakeholders",
    "functional-requirements",
    "security-compliance",
    "service-levels",
    "planning",
    "risk-register",
    "commercial",
    "evaluation",
    "submission",
    "approval",
    "appendix"
  ]);
  return sections.map((section) => ({
    ...section,
    pageBreakBefore: section.pageBreakBefore || majorBreaks.has(section.id)
  }));
}

function value(input: string | undefined, fallback = DEFAULT_TEXT): string {
  return input?.trim() || fallback;
}

function sentence(input: string): string {
  return /[.!?]$/.test(input.trim()) ? input.trim() : `${input.trim()}.`;
}

function lower(input: string): string {
  return input.charAt(0).toLowerCase() + input.slice(1);
}

function compact(items: Array<string | undefined | null>): string[] {
  return items.filter((item): item is string => Boolean(item?.trim()));
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("fr-FR", {
    year: "numeric",
    month: "long",
    day: "2-digit"
  }).format(new Date(value));
}

function extractDepartment(context: string | undefined): string {
  const text = value(context, "Direction demanderesse à confirmer");
  const match = text.match(/\b(Direction|Département|Service|Equipe|Équipe)\s+([A-ZÀ-Ÿa-zà-ÿ -]+)/);
  return match ? `${match[1]} ${match[2]}`.trim() : text.split(/\s+pour\s+/i)[0].slice(0, 90);
}

function requirementItems(input: string | undefined, defaults: string[]): string[] {
  const text = value(input, "");
  const extracted = text
    .split(/[,;\n]/)
    .map((item) => item.trim())
    .filter(Boolean)
    .map((item) => `Exigence obligatoire : ${item}.`);
  return extracted.length ? extracted : defaults;
}

function technicalRows(input: string | undefined): string[][] {
  const items = requirementItems(input, []);
  const rows = items.slice(0, 8).map((item) => [
    inferRequirementDomain(item),
    item.replace(/^Exigence obligatoire :\s*/i, ""),
    "Fiche technique, engagement écrit ou matrice de conformité"
  ]);
  return rows.length
    ? rows
    : [["Spécifications minimales", DEFAULT_TEXT, "Document fournisseur à joindre"]];
}

function inferRequirementDomain(item: string): string {
  if (/support|garantie|maintenance/i.test(item)) return "Support et garantie";
  if (/security|sécur|chiffrement|tpm|rgpd/i.test(item)) return "Sécurité";
  if (/ram|ssd|windows|cpu|webcam|laptop|équipement/i.test(item)) return "Caractéristiques techniques";
  return "Exigence générale";
}

function evaluationRows(input: string | undefined): EvaluationMatrixRow[] {
  const text = value(input, "40% qualité technique, 30% prix, 15% délai, 15% support");
  const rows = text
    .split(/[,;\n]/)
    .map((segment) => {
      const weight = segment.match(/(\d+(?:\.\d+)?)\s*%/);
      if (!weight) return null;
      const criterion = segment
        .replace(weight[0], "")
        .replace(/^[-:–—]+|[-:–—]+$/g, "")
        .trim();
      const normalizedCriterion = criterion || "Critère d'évaluation à préciser";
      return {
        criterion: normalizedCriterion,
        weight: `${weight[1]}%`,
        expectedEvidence: expectedEvidenceForCriterion(normalizedCriterion)
      };
    })
    .filter((row): row is EvaluationMatrixRow => row !== null);
  return rows.length
    ? rows
    : [{ criterion: "Qualité globale de l'offre", weight: "100%", expectedEvidence: text }];
}

function expectedEvidenceForCriterion(criterion: string): string {
  if (/prix|co[uû]t|commercial/i.test(criterion)) return "Bordereau de prix détaillé et conditions commerciales";
  if (/d[ée]lai|livraison|planning/i.test(criterion)) return "Planning ferme, délais de livraison et hypothèses logistiques";
  if (/support|garantie|sla/i.test(criterion)) return "Engagements de support, garantie et procédure d'escalade";
  return "Mémoire technique, conformité aux exigences et justificatifs";
}

function riskRows(answers: ProcurementAnswers, followUp: string): RiskMatrixRow[] {
  return [
    {
      risk: "Non-conformité technique de l'offre",
      probability: "Moyenne",
      impact: "Élevé",
      mitigation: "Exiger une matrice de conformité et des preuves techniques pour chaque exigence obligatoire.",
      owner: "Référent technique"
    },
    {
      risk: "Retard de livraison ou de démarrage",
      probability: answers.timeline ? "Moyenne" : "Élevée",
      impact: "Élevé",
      mitigation: `Demander un planning détaillé et des engagements compatibles avec : ${value(answers.timeline)}`,
      owner: "Titulaire"
    },
    {
      risk: "Dépassement budgétaire",
      probability: answers.budget ? "Faible" : "Moyenne",
      impact: "Moyen",
      mitigation: "Imposer un bordereau de prix complet, options séparées et coûts récurrents explicités.",
      owner: "Achats"
    },
    {
      risk: "Réserves contractuelles ou administratives",
      probability: "Moyenne",
      impact: "Moyen",
      mitigation: "Demander la liste exhaustive des réserves et refuser les ambiguïtés sur les clauses essentielles.",
      owner: "Juridique / conformité"
    },
    {
      risk: followUp ? `Point d'attention complémentaire : ${followUp}` : "Hypothèses non documentées par le fournisseur",
      probability: "Moyenne",
      impact: "Moyen",
      mitigation: "Faire confirmer les hypothèses dans l'offre et les intégrer aux conditions de réception.",
      owner: "Demandeur métier"
    }
  ];
}

function milestoneRows(answers: ProcurementAnswers): MilestoneRow[] {
  return [
    {
      phase: "Notification de commande",
      expectedTiming: "J0",
      supplierObligations: "Confirmer la réception de la notification et désigner un interlocuteur.",
      acceptanceEvidence: "Accusé de réception et contacts projet"
    },
    {
      phase: "Préparation et cadrage",
      expectedTiming: "J0 à J+5",
      supplierObligations: "Valider les quantités, contraintes, références et prérequis.",
      acceptanceEvidence: "Compte rendu de cadrage"
    },
    {
      phase: "Livraison ou réalisation",
      expectedTiming: value(answers.timeline),
      supplierObligations: "Exécuter les prestations selon le planning validé.",
      acceptanceEvidence: "Bon de livraison, rapport d'intervention ou PV de service fait"
    },
    {
      phase: "Réception et levée des réserves",
      expectedTiming: "À l'issue de la livraison",
      supplierObligations: "Corriger les écarts constatés et fournir la documentation finale.",
      acceptanceEvidence: "Procès-verbal de réception"
    }
  ];
}

function raciRows(): RaciRow[] {
  return [
    {
      activity: "Validation du besoin",
      accountable: "Demandeur métier",
      consulted: "Référent technique",
      informed: "Achats"
    },
    {
      activity: "Lancement de la consultation",
      accountable: "Achats",
      consulted: "Juridique / conformité",
      informed: "Soumissionnaires"
    },
    {
      activity: "Analyse technique et fonctionnelle",
      accountable: "Référent technique",
      consulted: "Demandeur métier",
      informed: "Achats"
    },
    {
      activity: "Décision d'attribution",
      accountable: "Décideur habilité",
      consulted: "Achats et métiers",
      informed: "Soumissionnaires"
    }
  ];
}

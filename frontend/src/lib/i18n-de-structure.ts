/** German translations for top-level circles and moving circles (English source strings as keys). */
const PAIRS: [string, string][] = [
  ['No parent circle (top level)', 'Kein übergeordneter Kreis (oberste Ebene)'],
  ['Top-level circle', 'Oberster Kreis'],
  ['A top-level circle has no parent circle. Only administrators can create or change top-level circles; the change is applied immediately and recorded in the history.', 'Ein oberster Kreis hat keinen übergeordneten Kreis. Nur Administratoren können oberste Kreise anlegen oder ändern; die Änderung gilt sofort und wird im Verlauf festgehalten.'],
  ['Move', 'Verschieben'],
  ['Move circle', 'Kreis verschieben'],
  ['New parent circle', 'Neuer übergeordneter Kreis'],
  ['Choose a new parent circle.', 'Neuen übergeordneten Kreis wählen.'],
  ['All subcircles and roles move with it. The governance workflow it inherits from its parent may change.', 'Alle Unterkreise und Rollen wandern mit. Der von der übergeordneten Ebene geerbte Governance-Workflow kann sich ändern.'],
  ['There is no other circle this circle can be moved to.', 'Es gibt keinen anderen Kreis, in den dieser Kreis verschoben werden kann.'],
]

export const DE_STRUCTURE: Record<string, string> = Object.fromEntries(PAIRS)

# Architektur von scch/kernel

## Technologie

Die gewünschte Kombination Angular, .NET und PrimeNG ist in dieser Umgebung nicht zuverlässig erzeugbar. scch/kernel nutzt deshalb den unterstützten Stack und behält die Architektur, die Domänengrenzen und die Containerisierung bei:

| Schicht | Umsetzung |
|---------|-----------|
| Frontend | React 19, TypeScript, Tailwind v4, shadcn/ui, TanStack Query, d3-hierarchy (Kartenlayout), Recharts |
| Backend | FastAPI (modulare Router + Service-Schicht), OpenAPI unter `/api/docs` |
| Datenbank | PostgreSQL, versionierte SQL-Migrationen (`backend/migrations/V*.sql`) |
| Deployment | `docker-compose.yml`, je ein Dockerfile für Backend und Frontend, Health-Checks, Volume für die Datenbank |

## Backend-Module (`backend/src`)

- `routes/` – dünne HTTP-Schicht: `session`, `structure`, `governance`, `meetings`, `work`, `goals`, `people`, `search`, `ai`, `admin`, `portfolio`, `catalog`, `crm` (siehe `portfolio-crm.md`).
- `services/ctx.py` – Mandant, Rolle des Aufrufers und Berechtigungsregeln. Jede Abfrage trägt `organization_id`.
- `services/governance.py` – Governance-Engine: Änderungsoperationen, Workflow-Regeln, Snapshots.
- `services/standard_roles.py` – Standardrollen (Circle Lead, Circle Representative, Facilitator, Secretary): Vorlagen, Anlage, Altbestand, Besetzung, Berechtigungen, abgeleitete Mitgliedschaft (siehe `standard-roles.md`).
- `services/orgdata.py` – Lesemodelle der Struktur (aktuell und zu einem Stichtag).
- `services/meeting_*.py`, `routes/meeting_*.py` – Meeting-Arbeitsbereich: Entitäts-Registry mit Berechtigungsprüfung, Templates/Serien/iCalendar, Live-Steuerung, Governance-Ablauf, Retrospective, Protokoll, Assistenten (siehe `meetings.md`).
- `services/search.py`, `services/analysis.py` – deterministische Suche, Überschneidungserkennung.
- `services/assistant.py`, `services/llm.py`, `services/secrets.py` – Circle Intelligence und anbieterunabhängige LLM-Schicht.
- `services/seed.py` – Demonstrationsorganisation (nur bei leerer Datenbank; per Admin zurücksetzbar).
- `services/portfolio.py`, `services/catalog.py` – reine Regeln (Finanzkennzahlen, Referenzfreigabe, Prüfrechte, Namensnormalisierung, Katalog-Zusammenführung).
- `services/seed_portfolio.py` – fiktive Portfolio- und CRM-Daten, nur für die Demo-Organisation und nur einmalig.

## Berechtigungsmodell

| Stufe | Bedeutung |
|-------|-----------|
| `org_admin` | Benutzer, Einstellungen, Audit-Log, Export; darf jeden Kreis governen |
| `member` | arbeitet mit Aufgaben, Spannungen, Anträgen; liest die gesamte Organisation |
| `observer` | nur lesen |

Governance-Befugnis entsteht **nicht** durch irgendeine Rolle, sondern nur durch Rollen mit dem Merkmal `can_govern` im Kreis oder einem übergeordneten Kreis. Eine Rolle zu halten gibt nie Administratorrechte. Aufgaben und Projekte unterscheiden Ausführung (Person) und Verantwortung (Rolle).

## Governance

Strukturänderungen sind **Änderungsoperationen** (`create_/update_/delete_` für Kreise und Rollen). Der wirksame Workflow eines Kreises wird vom nächsten Vorfahren mit eigener Einstellung geerbt, sonst gilt die Organisationsvorgabe (`direct`, `approval`, `consent`, `holacracy`).

- Im Modus `direct` und mit Governance-Befugnis wird sofort geändert; sonst entsteht automatisch ein Antrag.
- Anträge durchlaufen die Stufen ihres Workflows (Holacracy: Antrag, klärende Fragen, Reaktionen, Einwände, Integration, Entscheidung).
- Die Annahme wendet alle Operationen in **einer** Transaktion an. Schlägt eine fehl, bleibt die Struktur unverändert. Abgelehnte Anträge ändern nichts.
- Jede angewendete Operation schreibt einen versionierten Vorher/Nachher-Snapshot nach `governance_changes` (inkl. Akteur, Antrag, Begründung). Daraus entsteht die Historie und die Strukturansicht zu einem beliebigen Datum (`GET /api/structure?as_of=`).
- Zyklen in verschachtelten Kreisen werden serverseitig verhindert (`would_create_cycle`).
- Es kann mehrere oberste Kreise geben (Kreise ohne übergeordneten Kreis). Nur Administratoren legen sie an, machen einen Kreis dazu oder entfernen sie, und zwar immer direkt, weil es keinen übergeordneten Kreis gibt, der darüber entscheiden könnte. Der letzte verbleibende Kreis lässt sich nicht entfernen.
- Kreise lassen sich samt ihren Unterkreisen und Rollen unter einen anderen Kreis verschieben (`PATCH /api/circles/{id}` mit `parent_id`; `null` macht ihn zum obersten Kreis). Beim Anwenden muss die ausführende Person im Zielkreis governen dürfen; die Verschiebung steht als eigener Eintrag im Governance-Verlauf. Der geerbte Governance-Workflow richtet sich danach nach dem neuen übergeordneten Kreis.

Jeder Kreis trägt seine Standardrollen als normale Rollen mit `role_type`. Sie entstehen mit dem Kreis, sind vor dem Löschen und Verschieben geschützt und werden durch Ernennung oder moderierte Wahl besetzt; Besetzungen behalten ihre Historie. Details: `standard-roles.md`.

## KI-Schicht

- Ohne LLM-Anbieter bleibt alles nutzbar: Suche und Antworten sind deterministisch und stammen aus den Organisationsdaten.
- Ein OpenAI-kompatibler Endpunkt (Hosted oder On-Premise) wird unter Administration konfiguriert. Der Schlüssel wird verschlüsselt gespeichert (`APP_ENCRYPTION_KEY`, sonst abgeleitet aus `JWT_SECRET`) und nie an den Browser geliefert.
- Die KI ändert nie selbst Governance-Daten. Rollenvorschläge sind Entwürfe, die der Nutzer als normalen Antrag einreicht.
- `GET /api/ai/capabilities` beschreibt die Werkzeuge; MCP, KI-Agenten mit Rollen und semantische Suche sind **geplant**.

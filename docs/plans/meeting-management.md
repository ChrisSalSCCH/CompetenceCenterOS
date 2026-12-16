# Integriertes Meeting Management

## Überblick

Das bestehende Meeting-Modul (Termin, Teilnehmer, Agenda, Entscheidungen, Aufgaben, Facilitator/Secretary) wird **additiv** zu einem vollständigen Meeting-Arbeitsbereich ausgebaut. Meetings arbeiten ausschließlich mit den vorhandenen Entitäten (KPI, Projekte, Aufgaben, Spannungen, Governance-Anträge, Wahlen, OKR, Opportunities, Dokumente). Es entstehen keine parallelen Fachmodelle.

## Analyse des Bestands

| Bereich | Vorhanden | Verwendung im Meeting |
|---|---|---|
| Kreise, Rollen, Besetzungen, Standardrollen | `circles`, `roles` (`role_type`), `role_assignments`, `role_elections` | Teilnehmerregeln, Facilitator/Secretary-Vorschlag, Wahl-Agendapunkt |
| Purpose, Verantwortlichkeiten, Domains, Policies | `governance_items`, Governance-Engine, `governance_proposals`, `proposal_comments`, `governance_changes` | Governance-Meeting, Gegenüberstellung, Umsetzung, Historie |
| Aufgaben, Spannungen | `tasks` (hat `meeting_id`), `tensions` | Triage-Ergebnisse, Maßnahmenverfolgung |
| KPI, OKR | `metrics`, `metric_readings`, `objectives`, `key_results` | Metrics Review, Strategy Review |
| Projekte, Portfolio, Finanzen | `projects`, `project_milestones`, `project_finance` (+ Betrachter), `project_people` | Project Updates, Portfolio-Review (Finanzen nur mit Berechtigung) |
| CRM, Opportunities, Angebote | `crm_*`, `opportunities`, `proposals` | Opportunity Review (vorhandene Sichtbarkeitsregeln) |
| Dokumente | `documents`, `document_access` | Document Review |
| Entscheidungen | `governance_decisions` (hat `meeting_id`) | dokumentierte Entscheidungen |
| Kalender | `meeting_calendar_outbox` | Ausgangskorb für Outlook-Synchronisation |
| Suche, KI | `services/search.py`, `services/llm.py`, `services/assistant.py` | zentrale Entitätssuche, optionale Agenten |

**Fehlende Entitäten (werden ergänzt, weil für Meetings erforderlich):** wiederkehrende Checklisten eines Kreises, Risiken (falls noch nicht vorhanden), Meeting-Template/-Serie/-Protokoll/-Snapshots, Retrospective-Beiträge.

**Echtzeit:** Es gibt keinen WebSocket-Mechanismus. Die Synchronisation läuft über einen serverseitigen Revisionszähler je Meeting und kurzes Polling (ca. 2 s). Das trägt Verbindungsabbrüche (Wiederaufnahme holt den aktuellen Stand) und braucht keine neue Infrastruktur.

**Outlook/Microsoft 365:** Eine Graph-Anbindung braucht Mandanten-Zugangsdaten und ist nicht vorhanden. Umgesetzt wurden: stabile iCalendar-Einträge je Meeting und ein Serien-Feed (RFC 5545 mit fester UID, wachsender SEQUENCE, Teams-Link, Workspace-Link), der Ausgangskorb `meeting_calendar_outbox` und Terminkonflikt-Erkennung. Die Wiederholungsregel (RRULE) erzeugt die Instanzen im System; der Feed enthält jede Instanz einzeln, damit Sommerzeit-Wechsel nicht zu Abweichungen in Kalendern führen. Ein Connector kann den Korb später abarbeiten.

**Umsetzungsstand:** Siehe `docs/meetings.md`. Abweichend vom Entwurf gibt es `circle_checklist_items` statt zweier Checklisten-Tabellen und keine eigene Tabelle `meeting_calendar_links`-Synchronisation (die Tabelle ist angelegt, wird erst von einem Connector gefüllt).

**Audio/Transkription:** Wird nicht umgesetzt; die KI arbeitet nur mit vorhandenen Notizen.

## Look & feel

Kein neues Design: das bestehende Designsystem (`paper-card`, `Section`, `Pill`, shadcn/ui) wird verwendet. Der Workspace ist ein Dreispalter (Ablauf links, Inhalt Mitte, Kontext rechts), der Präsentationsmodus zeigt nur den aktuellen Inhalt in großer Schrift.

## Datenmodell (Migration V010, nur additiv)

- `meeting_templates` (je Organisation, `key`, `version`, `phases` JSONB, Rollen, Entscheidungsregeln, Dokumentationsanforderungen) und `meeting_template_history`.
- `meeting_series` (Template + Version, Kreise/Projekte, RRULE, Teilnehmerregeln, Standardagenda, wiederkehrende KPI/Checklisten/Entitäten).
- `meetings` erweitert: `series_id`, `template_key`, `template_version`, `phases_snapshot`, `phase_key`, `paused`, `live_rev`, Zeitstempel Start/Ende, Teams-Link, `ical_uid`, `ical_sequence`.
- `agenda_items` erweitert: `item_type`, `proposer_id`, `role_id`, `description`, `desired_outcome`, `phase_key`, `priority`, `timebox_min`, `carried_from_id`.
- `meeting_entity_refs` (Referenz, dynamische Abfrage, Snapshot mit Zeitpunkt und Version).
- `meeting_outcomes` (erzeugte/geänderte Entität, Agendapunkt, Auslöser, Rolle, Umsetzungsstatus).
- `meeting_participants` erweitert: Teilnahmeart (Teilnehmer, stimmberechtigt, Gast, extern), Vertretung.
- `meeting_minutes` + Versionen (Entwurf, geprüft, veröffentlicht, Korrekturen).
- `retro_items` (Spalte, anonym, Gruppe, Punkte), `circle_checklists`, `checklist_items`, `checklist_results`.
- `meeting_calendar_links` (externe ID, ETag, Sync-Status).

## Meetingtypen

Tactical, Governance, Strategy, Retrospective, Sync und Custom sind Systemtemplates (konfigurierbar, versioniert). Bestehende Meetings behalten ihre Template-Version über `phases_snapshot`.

## Reihenfolge

Zuerst Planung, Tactical, Governance, Entitätsintegration und Protokoll; danach Strategy, Retrospective, Sync/Custom, KI-Agenten.

## Berechtigungen

Jeder Lese-/Schreibzugriff prüft serverseitig: Meeting-Teilnahme (bzw. Kreiszugehörigkeit) **und** die Berechtigung für die referenzierte Entität (z. B. Projektfinanzen nur für Betrachter, Opportunity-Beträge nur für berechtigte Rollen). Snapshots enthalten nur das, was der Betrachter beim Lesen sehen darf. Nicht autorisierte Änderungen werden als Aufgabe an die zuständige Rolle gegeben.

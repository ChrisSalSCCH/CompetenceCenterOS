# Meeting Management

Meetings sind Arbeitsbereiche: Sie planen, bereiten vor, führen durch und dokumentieren – mit den vorhandenen Daten der Organisation. Es gibt keine kopierten Fachdaten: Ein Meeting **verweist** auf KPIs, Projekte, Aufgaben, Spannungen, Anträge, Wahlen, Opportunities und Dokumente und prüft dabei jedes Mal die Berechtigung der Person, die gerade zusieht.

## Ablauf

1. **Planen** (`/meetings`): Liste, Kalender, Serien, Templates. Ein Meeting entsteht aus einem Template (Tactical, Governance, Strategy, Retrospective, Sync, General, Custom). Das Template legt Phasen, Zeitboxen und Agenda fest und wird im Meeting als `phases_snapshot` festgehalten – spätere Änderungen am Template betreffen bestehende Meetings nicht.
2. **Vorbereiten** (Reiter *Vorbereitung*): Agenda mit Einbringer, Beschreibung, gewünschtem Ergebnis, Rolle und Zeitbox; Daten über die zentrale Suche oder Abfragen (aktive Projekte, überfällige Meilensteine, KPIs weit vom Ziel …) anhängen, als Momentaufnahme einfrieren; offene Maßnahmen, übernommene Themen und Entscheidungen des letzten Meetings; Vorschläge der Assistenten.
3. **Durchführen** (Reiter *Arbeitsbereich*): Dreispalter mit Ablauf/Agenda links, Inhalt der aktuellen Phase in der Mitte, Erfassen/Personen/Daten/Assistent rechts. Moderation startet, pausiert, wechselt Phasen und schließt ab. Der Präsentationsmodus zeigt nur Thema, Daten und Timer.
4. **Dokumentieren** (Reiter *Protokoll*): Beim Abschluss entsteht ein Entwurf, der durch Secretary oder Moderation geprüft und veröffentlicht wird. Korrekturen nach der Veröffentlichung brauchen eine Begründung und werden eine neue Version. PDF- und Druckansicht.
5. **Nachverfolgen**: Unerledigte oder zurückgestellte Themen wandern genau einmal in das nächste Meeting derselben Serie; Maßnahmen bleiben Aufgaben und werden in der Vorbereitung als offen angezeigt.

## Meetingtypen

| Typ | Phasen |
|-----|--------|
| Tactical | Check-in, Checklisten, KPIs, Projekt-Updates, Agenda-Aufbau, Spannungen, Abschluss |
| Governance | Check-in, Agenda-Aufbau, dann je Antrag: Vorstellung, Klärende Fragen, Reaktionen, Änderung, Einwände, Integration, Entscheidung, Umsetzung; Abschluss |
| Strategy | Check-in, Ziele/OKR, KPIs und Finanzen, Portfolio, Opportunities, Risiken, Prioritäten und Entscheidungen, Abschluss |
| Retrospective | Check-in, Sammeln (privat), Gruppieren, Punkte vergeben, Besprechen, Maßnahmen, Abschluss |
| Sync / General / Custom | Freie Agenda mit Kontext (Kreise, Projekte, Opportunities, Kunden, Personen, Produkt, Initiative) |

Check-in und Abschlussrunde werden **nie** protokolliert. Templates sind unter *Templates* anpassbar (Administration), jede Änderung ist eine neue Version.

### Governance im Detail

Die Phasen eines Antrags bewegen den vorhandenen Antrag durch seinen Workflow (`governance_proposals`); Kommentare, Einwände und die Annahme laufen über dieselben Regeln wie auf der Governance-Seite. Die Moderation prüft jeden Einwand (gültig / nicht gültig mit Begründung) und schließt ihn nach der Integration. **Eine Annahme ist nur ohne offene Einwände möglich**; sie ändert die Struktur in einer Transaktion und schreibt `governance_changes` samt Meeting-Verweis. Es gibt keine Mehrheitsabstimmung. Anträge können nur im Meeting des eigenen Kreises bearbeitet werden. Der Antragsteller (oder die Moderation) kann den Antrag im Meeting ändern; die Gegenüberstellung Vorher/Nachher zeigt Zweck, Verantwortlichkeiten, Domänen, Policies und Befugnisse.

### Retrospective

Methoden: Start/Stop/Continue, Lief gut/Verbessern, Mad/Sad/Glad, 4 Ls, eigene Spalten. Notizen sind bis zum Ende der Sammelphase **nur für die Autorin oder den Autor sichtbar** und standardmäßig anonym (auch danach nennt die Oberfläche keinen Autor). Gruppen erhalten die Punkte gemeinsam (3 Punkte je Person). Maßnahmen sind normale Aufgaben; frühere Maßnahmen werden angezeigt.

## Ergebnisse und Rechte

Ergebnisse (`POST /api/meetings/{id}/outcomes`) werden mit den Rechten der erfassenden Person angelegt: Aufgabe, Projekt, Entscheidung, Risiko, Spannung, KPI-Wert, Projekt-Update. Darf die Person ein Objekt nicht ändern (KPI-Wert, Projektstatus), entsteht stattdessen eine **Anfrage**: eine Aufgabe für die zuständige Rolle (bei KPIs die KPI-Rolle, sonst der Circle Lead). Jedes Ergebnis steht in `meeting_outcomes` mit Auslöser, Rolle und Zeitpunkt; Entscheidung und Umsetzung bleiben getrennt.

Lesen darf jedes Organisationsmitglied; Schreiben im Meeting nur Teilnehmende, Moderation, Secretary und Administratoren. Beobachter schreiben nie. Entwürfe des Protokolls sehen nur Beteiligte. Finanzen sehen nur Administratoren, Projektleitung und freigegebene Personen; vertrauliche Dokumente nur Berechtigte; Beträge von Opportunities sehen Beobachter nicht. Gespeicherte Momentaufnahmen geschützter Typen werden beim Lesen erneut geprüft, Beträge werden bei Bedarf entfernt. Finanzen, eingeschränkte Dokumente und Beträge kommen **nie** in Protokolle.

## Serien, Termine, Kalender

Serien erzeugen Instanzen im Voraus (90 Tage) aus einer Wiederholungsregel (täglich, wöchentlich, 14-tägig, monatlich; Teilmenge von RFC 5545) in einer Zeitzone (Standard Europe/Vienna) – die Uhrzeit bleibt über die Sommerzeit-Umstellung gleich. Änderungen an der Serie gelten für künftige, nicht einzeln bearbeitete Instanzen; vergangene bleiben, gelöschte oder verschobene Termine werden nicht neu erzeugt.

Kalender: Jedes Meeting hat eine feste UID und eine mit jeder Änderung wachsende SEQUENCE (`GET /api/meetings/{id}/calendar.ics`, Serien-Feed `GET /api/meeting-series/{id}/calendar.ics`), dazu Teams-Link und Workspace-Link. Änderungen von Moderation, Secretary, Termin und Absagen landen in `meeting_calendar_outbox`; eine direkte Outlook/Microsoft-365-Anbindung (Graph) gibt es nicht, ein Connector kann den Ausgangskorb später abarbeiten. Terminkonflikte von Teilnehmenden werden beim Anlegen gemeldet (`POST /api/meetings/conflict-check`, `GET /api/meetings/{id}/conflicts`).

## Echtzeit

Der Arbeitsbereich fragt alle 2,5 Sekunden `GET /api/meetings/{id}/live?since=<rev>` ab. Die Revision setzt sich aus einem Zähler am Meeting und dem letzten Änderungszeitpunkt der verknüpften Anträge, Wahlen, Aufgaben und Retro-Notizen zusammen; ohne Änderung kommt eine winzige Antwort. Nach einem Verbindungsabbruch liefert die nächste erfolgreiche Anfrage den aktuellen Stand, es geht nichts verloren. Eine WebSocket-Anbindung gibt es nicht.

## Assistenten

Vorbereitung, Assistent im Meeting und Nachbereitung arbeiten **regelbasiert** (überfällige Meilensteine, KPIs weit vom Ziel, offene Spannungen, Aktionszeilen in Notizen). Auf Wunsch fragen sie zusätzlich den unter Administration eingerichteten KI-Anbieter. Sie schlagen nur Agendapunkte, Aufgaben, Notizen und Fragen vor; erst die Annahme durch eine berechtigte Person legt etwas an, Aufgaben bleiben ohne Zuständige, solange die annehmende Person niemanden wählt. Governance-Änderungen, Rollenzuweisungen und Personalentscheidungen kann die KI nicht vorschlagen. Es gibt keine Audioaufnahme.

## Datenmodell (Migrationen V010 bis V013)

`meeting_templates` (+ `_history`), `meeting_series`, `meeting_entity_refs`, `meeting_outcomes`, `meeting_minutes` (+ `_versions`), `retro_items`, `retro_votes`, `circle_checklist_items`, `checklist_results`, `risks`, `meeting_guests`, `meeting_calendar_links`, `meeting_suggestions`; erweitert wurden `meetings`, `agenda_items`, `meeting_participants` und `proposal_comments`.

## API-Überblick

| Bereich | Endpunkte |
|---------|-----------|
| Registry | `GET /api/meetings/entities/search`, `GET /api/meetings/entities/{typ}/{id}`, `GET /api/meetings/queries/{name}`, `GET /api/meetings/backlinks`, `GET /api/meetings/my-overview` |
| Verweise | `GET/POST /api/meetings/{id}/refs`, `POST /api/meetings/refs/{ref}/snapshot`, `DELETE /api/meetings/refs/{ref}` |
| Templates/Serien | `/api/meeting-templates`, `/api/meeting-series` |
| Live | `GET /api/meetings/{id}/live`, `pause`, `resume`, `phase`, `agenda/reorder`, `outcomes` |
| Tactical | `/api/circles/{id}/checklist`, `/api/meetings/{id}/checklist`, `/api/meetings/{id}/review/{art}`, `agenda/{item}/resolve-tension` |
| Governance | `/api/meetings/{id}/proposals[...]` (`process`, `phase`, `amend`, `decide`), `objections/{id}/test`, `objections/{id}/integrate` |
| Retrospective | `/api/meetings/{id}/retro[...]`, `PUT /api/meetings/{id}/context` |
| Protokoll | `/api/meetings/{id}/minutes[...]` (`generate`, `review`, `publish`, `versions`, `.pdf`), `GET /api/meeting-minutes`, `carry-over`, `preparation` |
| Assistenten | `/api/meetings/{id}/suggestions[...]` |

# Standardrollen

Jeder Kreis hat vier Standardrollen: **Circle Lead**, **Circle Representative**, **Facilitator** und **Secretary**. Sie sind normale Zeilen der Tabelle `roles` (Spalte `role_type`), werden über normale `role_assignments` besetzt und erscheinen deshalb überall dort, wo Rollen vorkommen (Organisationskarte, Suche, Aufgaben, „Meine Rollen“). Es gibt keine zweite Datenstruktur.

## Rollenarten

| Art | Merkmal | Verhalten |
|-----|---------|-----------|
| Standardrolle | `role_type` ist einer der vier Typen | nicht löschbar, nicht verschiebbar, genau ein Inhaber, darf unbesetzt sein |
| Fachliche Rolle | `role_type = CUSTOM`, ohne `project_id` | wie bisher |
| Projektrolle | `role_type = CUSTOM`, mit `project_id` | wie eine fachliche Rolle, in der Oberfläche gekennzeichnet |

Die Typen sind stabile Schlüssel. Der angezeigte Name kommt aus der Vorlage der Organisation und lässt sich ändern.

## Anlage und Altbestand

- Neuer Kreis: Die Rollen entstehen im selben Vorgang wie der Kreis (`ensure_standard_roles`). Ein oberster Kreis hat **keinen** Circle Representative, weil es keinen Kreis darüber gibt.
- Verschieben: Wird ein Kreis unter einen anderen gehängt, entsteht sein Circle Representative. Wird er zum obersten Kreis, entfällt die Rolle; eine bestehende Besetzung endet mit dem Grund `role_removed` und bleibt in der Historie.
- Löschen: Ein Kreis ist löschbar, wenn nur unbesetzte Standardrollen übrig sind. Besetzte Standardrollen oder fachliche Rollen müssen zuerst freigegeben bzw. verschoben werden.
- Start (nach den Migrationen): `reconcile_all` ordnet vorhandene Rollen eindeutig zu (z. B. „Facilitator“, „Secretary“, „… Lead“ mit Governance-Befugnis), ergänzt fehlende Rollen und kennzeichnet Mehrdeutiges mit `needs_review`. Der Abgleich ist idempotent und löscht oder überschreibt nichts. Texte und Inhaber bleiben unverändert.
- Klärung: Administratoren entscheiden im Reiter „Standardrollen“ des Kreises, ob eine gekennzeichnete Rolle eine Standardrolle ist. Eine getroffene Entscheidung wird nicht erneut überschrieben (`review_note = RESOLVED`).

## Besetzung

Jede Besetzung hat `assignment_type` (`direct`, `appointment`, `election`), `valid_from`, optional `valid_to`, Begründung (`decision_note`) und Entscheider. Endet sie, bleibt die Zeile mit `deleted_at` und `ended_reason` (`removed`, `replaced`, `resigned`, `term_ended`, `role_removed`) als Historie bestehen.

| Rolle | Standardverfahren | Wer darf |
|-------|-------------------|----------|
| Circle Lead | Ernennung | Inhaber des Circle Lead des übergeordneten Kreises; bei obersten Kreisen Administratoren |
| Circle Representative, Facilitator, Secretary | Wahl, Amtszeit 12 Monate | Moderation der Wahl; Administratoren dürfen direkt ernennen |

Verfahren und Amtszeit sind je Rolle in der Organisation einstellbar (Administration, Reiter „Standardrollen“). Beobachter können keine Standardrolle halten. Die normale Zuweisung (`POST /api/roles/{id}/assignments`) ist für Standardrollen gesperrt (`STANDARD_ROLE_USE_APPOINTMENT`).

Abgelaufene Amtszeiten werden beim Start und danach alle fünf Minuten bei Anfragen geschlossen (`expire_assignments`); der letzte Tag der Amtszeit zählt noch.

## Wahlprozess

`POST /api/roles/{id}/elections` startet eine Wahl. Moderation: Facilitator des Kreises (bei der Wahl des Facilitators der Circle Lead; ohne Facilitator der Circle Lead) sowie Administratoren.

1. **Nominierung** – jedes stimmberechtigte Mitglied nominiert eine Person (änderbar). Stimmberechtigt sind die Rolleninhaber des Kreises und die Circle Representatives seiner Unterkreise; Beobachter nicht.
2. **Vorschlag** – die Moderation schlägt eine nominierte Person mit Begründung vor.
3. **Einwände** – begründete Einwände; sie werden geklärt oder zurückgezogen. Die Moderation kann den Vorschlag zurücknehmen.
4. **Bestätigung** – Moderation oder Secretary halten das Ergebnis fest. Mit offenen Einwänden ist das nicht möglich (`OBJECTIONS_OPEN`). Die Besetzung entsteht mit `assignment_type = election`, Verweis auf die Wahl und einem Eintrag in `governance_decisions`.

Eine Wahl lässt sich bis zur Bestätigung abbrechen; Nominierungen und Einwände bleiben dokumentiert. Pro Rolle läuft höchstens eine Wahl.

## Abgeleitete Mitgliedschaft

Der Circle Representative eines Unterkreises ist Mitglied des übergeordneten Kreises. Diese Mitgliedschaft wird bei jeder Abfrage berechnet (`circle_members`, `derived_memberships`) und nie gespeichert. Sie erzeugt keine Rolle im übergeordneten Kreis und keine Systemrechte, erscheint aber bei Teilnehmern von Meetings, Wahlberechtigten, im Kreis, im Personenprofil und in „Meine Rollen“.

## Meetings

- Beim Anlegen sind Facilitator und Secretary des Kreises vorbelegt (`meetings.facilitator_id`, `meetings.secretary_id`). Wer anders gewählt wird, gilt als **Vertretung** (`*_is_substitute`).
- Teilnehmer sind standardmäßig alle Mitglieder des Kreises einschließlich der abgeleiteten.
- Ändert sich die Besetzung von Facilitator oder Secretary, folgen alle künftigen, geplanten Meetings ohne Vertretung.
- Änderungen an Organisatoren, Terminen und Absagen schreiben Einträge in `meeting_calendar_outbox`. Ein Kalenderanschluss (z. B. Outlook) kann sie später abarbeiten; ein solcher Anschluss ist noch **nicht** umgesetzt.
- Im Meeting werden laufende Wahlen des Kreises verlinkt.

## Vorlagen

`standard_role_templates` je Organisation: Anzeigename, Zweck, Verantwortlichkeiten, Verfahren, Amtszeit, Version. Jede Änderung erhöht die Version und schreibt `standard_role_template_history`. Bestehende Rollen ändern sich erst über „Auf Kreise anwenden“; das betrifft nur Rollen, die nicht per Governance angepasst wurden (`template_customized`) und nie die Besetzung.

## Schnittstellen

| Endpunkt | Zweck |
|----------|-------|
| `GET /api/circles/{id}/standard-roles` | Karten mit Inhaber, Historie, laufender Wahl, Rechten, Mitgliedern |
| `GET /api/standard-roles/overview` | alle Standardrollen der Organisation, unbesetzte, zu klärende |
| `POST /api/roles/{id}/appoint` | Ernennung mit Begründung |
| `POST /api/roles/{id}/resolve-standard` | Altbestand klären (Administratoren) |
| `POST /api/roles/{id}/elections`, `GET /api/elections/{id}` | Wahl starten, anzeigen |
| `PUT/DELETE /api/elections/{id}/nomination` | nominieren, zurückziehen |
| `POST /api/elections/{id}/propose`, `/reopen`, `/confirm`, `/cancel` | Moderation und Ergebnis |
| `POST/PATCH /api/elections/{id}/objections` | Einwände |
| `GET/PUT /api/standard-roles/config`, `.../history`, `POST .../{type}/apply` | Vorlagen (Schreiben nur Administratoren) |
